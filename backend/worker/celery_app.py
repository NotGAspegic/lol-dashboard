import time

from celery import Celery
from celery.schedules import crontab
from celery.signals import heartbeat_sent, task_postrun, task_prerun
from config import settings
from metrics import record_celery_task
from utils.operations import count_task, player_task, report

celery_app = Celery("lol_dashboard")
celery_app.set_default()
celery_app.conf.broker_url = settings.redis_url
celery_app.conf.result_backend = settings.redis_url
celery_app.conf.task_serializer = "json"
celery_app.conf.result_serializer = "json"
celery_app.conf.accept_content = ["json"]
celery_app.conf.task_track_started = True
celery_app.conf.task_acks_late = True
celery_app.conf.worker_prefetch_multiplier = 1
celery_app.conf.include = [
    "worker.tasks.ping",
    "worker.tasks.ingest",
    "worker.tasks.refresh",
    "worker.tasks.ml",
]
celery_app.conf.task_routes = {
    "worker.tasks.ingest.*": {"queue": "ingestion"},
    "worker.tasks.refresh.*": {"queue": "refresh"},
    "worker.tasks.ml.*": {"queue": "ingestion"},
    "worker.tasks.ping": {"queue": "refresh"},
}
celery_app.conf.timezone = "UTC"
celery_app.conf.beat_schedule = {
    "refresh-queue-heartbeat": {
        "task": "worker.tasks.ping",
        "schedule": 300.0,
        "options": {"queue": "refresh"},
    },
    "refresh-all-summoners": {
        "task": "worker.tasks.refresh.refresh_all_tracked_summoners",
        "schedule": 60.0,
        "options": {"queue": "ingestion", "expires": 55},
    },
    "retry-failed-ingestions": {
        "task": "worker.tasks.ingest.retry_failed_ingestions",
        "schedule": crontab(hour="3", minute="0"),  # 3am UTC daily
        "options": {"queue": "ingestion"},
    },
    "retrain-models-weekly": {
        "task": "worker.tasks.ml.retrain_models_weekly",
        "schedule": crontab(day_of_week="sun", hour="2", minute="0"),
        "options": {"queue": "ingestion"},
    },
    # Each successful rolling refresh already saves a daily rank snapshot.
}


def _metric_task_name(task: object | None) -> str:
    return getattr(task, "name", None) or "unknown"


_last_beat = 0.0


@heartbeat_sent.connect
def _worker_alive(sender=None, **kwargs):
    global _last_beat
    now = time.monotonic()
    if now - _last_beat >= 20:
        _last_beat = now
        hostname = getattr(getattr(sender, "eventer", None), "hostname", "") or ""
        report("interactive" if hostname.startswith("click@") else "background")


@task_prerun.connect
def _record_task_started(task=None, args=None, task_id=None, **kwargs) -> None:
    record_celery_task(_metric_task_name(task), "started")
    player_task(_metric_task_name(task), args, task_id, done=False)


@task_postrun.connect
def _record_task_finished(
    task=None, state=None, args=None, task_id=None, retval=None, **kwargs
) -> None:
    record_celery_task(_metric_task_name(task), state or "unknown")
    player_task(_metric_task_name(task), args, task_id, done=True)
    count_task(_metric_task_name(task), state or "unknown", retval)
