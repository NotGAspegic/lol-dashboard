from typing import Any

from pydantic import AliasChoices, AliasPath, BaseModel, ConfigDict, Field


class SummonerDTO(BaseModel):
    """Subset of Riot Summoner DTO used by this project."""

    model_config = ConfigDict(extra="ignore")

    puuid: str
    id: str | None = Field(
        default=None,
        description="Encrypted summoner ID (encryptedSummonerId). May be absent in some responses.",
    )
    profileIconId: int
    summonerLevel: int
    gameName: str | None = None
    tagLine: str | None = None


class AccountDTO(BaseModel):
    """Subset of Riot account-v1 DTO used for friendly profile identity."""

    model_config = ConfigDict(extra="ignore")

    puuid: str
    gameName: str
    tagLine: str


class LeagueEntryDTO(BaseModel):
    """Subset of Riot league-v4 entry data used for ranked profile summaries."""

    model_config = ConfigDict(extra="ignore")

    queueType: str
    tier: str
    rank: str | None = None
    leaguePoints: int
    wins: int
    losses: int
    hotStreak: bool = False
    veteran: bool = False
    freshBlood: bool = False
    inactive: bool = False


class ParticipantDTO(BaseModel):
    """Blueprint subset of Riot Match Participant DTO used by this project."""

    model_config = ConfigDict(extra="ignore")

    puuid: str
    participantId: int | None = Field(default=None, ge=1)
    item0: int | None = None
    item1: int | None = None
    item2: int | None = None
    item3: int | None = None
    item4: int | None = None
    item5: int | None = None
    item6: int | None = None

    @property
    def inventory(self) -> list[int] | None:
        slots = [getattr(self, f"item{i}") for i in range(7)]
        return [v or 0 for v in slots] if any(v is not None for v in slots) else None

    kills: int
    deaths: int
    assists: int
    totalDamageDealtToChampions: int
    goldEarned: int
    visionScore: int
    minionsKilled: int = Field(
        default=0,
        validation_alias=AliasChoices("minionsKilled", "totalMinionsKilled"),
    )
    neutralMinionsKilled: int = 0
    championId: int
    teamId: int
    individualPosition: str
    teamPosition: str | None = None
    win: bool
    summoner1Id: int | None = None
    summoner2Id: int | None = None
    challenges: dict[str, Any] = Field(default_factory=dict)
    perks: dict[str, Any] = Field(default_factory=dict)


class MatchInfoDTO(BaseModel):
    """Core match metadata used by the application blueprint."""

    model_config = ConfigDict(extra="ignore")

    gameId: int
    gameDuration: int
    gameStartTimestamp: int
    queueId: int
    gameVersion: str


class MatchDTO(BaseModel):
    """Match payload composed of core match info and participant stats."""

    model_config = ConfigDict(extra="ignore")

    info: MatchInfoDTO
    participants: list[ParticipantDTO] = Field(
        default_factory=list,
        validation_alias=AliasChoices("participants", AliasPath("info", "participants")),
    )


class PositionDTO(BaseModel):
    """2D map coordinate for a participant state in a timeline frame."""

    model_config = ConfigDict(extra="ignore")

    x: int
    y: int


class ParticipantFrameDTO(BaseModel):
    """Per-participant frame stats extracted from Riot timeline payloads."""

    model_config = ConfigDict(extra="ignore")

    participantId: int
    currentGold: int
    totalGold: int
    xp: int
    level: int
    minionsKilled: int
    jungleMinionsKilled: int
    position: PositionDTO


class TimelineFrameDTO(BaseModel):
    """Timeline frame payload composed of participant frame snapshots."""

    model_config = ConfigDict(extra="ignore")

    participantFrames: list[ParticipantFrameDTO] = Field(default_factory=list)


def validate_timeline_payload(timeline_payload: dict[str, Any]) -> dict[str, Any]:
    """Validate timeline frames and participant frame records using project DTOs."""
    info = timeline_payload.get("info")
    if not isinstance(info, dict):
        raise TypeError("Timeline payload missing 'info' object.")

    frames = info.get("frames")
    if not isinstance(frames, list):
        raise TypeError("Timeline payload missing 'info.frames' list.")

    normalized_frames: list[dict[str, Any]] = []

    for frame_index, frame in enumerate(frames):
        if not isinstance(frame, dict):
            raise TypeError(f"Timeline frame at index {frame_index} must be an object.")

        timestamp = frame.get("timestamp")
        if not isinstance(timestamp, int):
            raise TypeError(
                f"Timeline frame at index {frame_index} is missing integer 'timestamp'."
            )

        participant_frames_raw = frame.get("participantFrames")
        if not isinstance(participant_frames_raw, (dict, list)):
            raise TypeError(
                f"Timeline frame at index {frame_index} has invalid 'participantFrames'."
            )

        participant_items = (
            participant_frames_raw.items()
            if isinstance(participant_frames_raw, dict)
            else ((None, participant_frame) for participant_frame in participant_frames_raw)
        )

        participant_frames_payload: list[dict[str, Any]] = []
        for participant_key, participant_frame in participant_items:
            if not isinstance(participant_frame, dict):
                raise TypeError(
                    f"participantFrames entry in frame {frame_index} must be an object."
                )

            candidate_payload = dict(participant_frame)
            if candidate_payload.get("participantId") is None and participant_key is not None:
                candidate_payload["participantId"] = int(participant_key)

            participant_frames_payload.append(candidate_payload)

        frame_dto = TimelineFrameDTO.model_validate(
            {"participantFrames": participant_frames_payload}
        )
        normalized_frames.append(
            {
                "timestamp": timestamp,
                "participantFrames": [
                    participant_frame.model_dump()
                    for participant_frame in frame_dto.participantFrames
                ],
            }
        )

    return {"frames": normalized_frames}
