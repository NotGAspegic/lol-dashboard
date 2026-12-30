"""Create a dedicated signing key and OCI profile outside the checkout."""

import hashlib
import re
from pathlib import Path

import oci
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

REGION = "eu-milan-1"
DIRECTORY = Path.home() / ".oci"
CONFIG = DIRECTORY / "farsight-config"
KEY = DIRECTORY / "farsight-api.pem"


def read_config():
    config = oci.config.from_file(str(CONFIG))
    config["region"] = REGION
    oci.config.validate_config(config)
    return config


def setup():
    if CONFIG.exists():
        read_config()
        print("Dedicated profile already configured. Run ./scripts/oracle-watch.sh check")
        return

    DIRECTORY.mkdir(mode=0o700, exist_ok=True)
    if not KEY.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        with KEY.open("xb") as f:
            KEY.chmod(0o600)
            f.write(key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                serialization.NoEncryption(),
            ) + b"OCI_API_KEY\n")
    key = serialization.load_pem_private_key(KEY.read_bytes(), password=None)
    public = key.public_key()
    der = public.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    fingerprint = hashlib.md5(der, usedforsecurity=False).digest().hex(":")
    print("In Oracle Cloud, open your profile > User settings > Tokens and keys > API keys.")
    print("Choose Add API key > Paste public key. Copy the entire PUBLIC key below, then click Add.\n")
    print(public.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode())
    print("Paste the Configuration File Preview here in Kali, including the key_file line.")
    print("Press Enter after the last line. Never paste a private key.")
    fields = {}
    while True:
        line = input().strip()
        name, sep, value = line.partition("=")
        name = name.strip()
        if name == "key_file" or (not line and fields):
            break
        if sep and name in ("user", "tenancy", "fingerprint"):
            fields[name] = value.strip()
    if fields.get("fingerprint", "").lower() != fingerprint:
        raise SystemExit("Fingerprint mismatch. Run setup again with the preview for this public key.")
    for name in ("user", "tenancy"):
        if not re.fullmatch(r"ocid1\." + name + r"\.[a-zA-Z0-9._-]+", fields.get(name, "")):
            raise SystemExit("Missing or invalid " + name + " OCID. Run setup again.")
    config = dict(fields, region=REGION, key_file=str(KEY))
    oci.config.validate_config(config)
    with CONFIG.open("x") as f:
        CONFIG.chmod(0o600)
        print("[DEFAULT]", file=f)
        for name, value in config.items():
            print(f"{name}={value}", file=f)
    print("Saved the Milan profile locally. Run ./scripts/oracle-watch.sh start")
