"""Issue an RSA-sealed, one-object Cloudinary upload grant. Never output keys or unsigned media."""
import base64, hashlib, json, os, subprocess, time
from pathlib import Path

PID="motionblueprintlab/EP11_R3_6db9784548e53b9b_PRIVATE"
UPLOAD={"asset_folder":"motionblueprintlab","overwrite":"false","public_id":PID,
        "type":"authenticated","use_asset_folder_as_public_id_prefix":"false"}
OPTIONS=["-pkeyopt","rsa_padding_mode:oaep","-pkeyopt","rsa_oaep_md:sha256","-pkeyopt","rsa_mgf1_md:sha256"]

def sign(params, secret):
    canonical='&'.join(f'{k}={v}' for k,v in sorted(params.items()))
    return hashlib.sha256((canonical+secret).encode()).hexdigest()

def packet(key, secret, now):
    if not key or not secret:
        raise SystemExit("DEDICATED_CLOUDINARY_CREDENTIAL_MISSING")
    dl={"public_id":PID,"type":"authenticated","format":"mp4","timestamp":now,"expires_at":now+600}
    return json.dumps([now,key,sign(UPLOAD|{"timestamp":now},secret),sign(dl,secret)],
                      separators=(',',':')).encode()

def seal(target, payload):
    return subprocess.run(["openssl","pkeyutl","-encrypt","-pubin","-inkey",str(target),*OPTIONS],
                          input=payload,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True).stdout

def cli():
    if int(time.time())>=1796723730:
        raise SystemExit("ONE_TIME_EP11_SLOT_EXPIRED")
    here=Path(__file__).resolve().parent
    payload=packet(os.environ.get("MBL_CLOUDINARY_API_KEY"),os.environ.get("MBL_CLOUDINARY_API_SECRET"),int(time.time()))
    encrypted=seal(here/"ep11_ingress_receiver.pem",payload)
    print("MBL_EP11_RSA_SEALED_V1 " + base64.b64encode(encrypted).decode(),flush=True)

if __name__=="__main__": cli()
