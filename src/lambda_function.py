import io
import json
import os
import uuid
from datetime import datetime, timezone
from urllib.parse import unquote_plus

import boto3
from PIL import Image, ImageDraw

s3 = boto3.client("s3")
dynamodb = boto3.resource("dynamodb")
sns = boto3.client("sns")

OUT_BUCKET = os.environ["OUT_BUCKET"]
TABLE_NAME = os.environ["TABLE_NAME"]
PK_NAME = os.environ["PK_NAME"]
SNS_TOPIC_ARN = os.environ["SNS_TOPIC_ARN"]
ALLOWED_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def add_watermark(img: Image.Image, text: str = "amirtheswe") -> Image.Image:
    copy = img.copy()
    draw = ImageDraw.Draw(copy)
    draw.rectangle([10, 10, 120, 32], fill=(0, 0, 0))
    draw.text((16, 16), text, fill=(255, 255, 255))
    return copy


def compress_to_limit(img: Image.Image, max_bytes: int = 51200) -> tuple[bytes, Image.Image]:
    work = img.convert("RGB")
    work.thumbnail((1024, 1024))
    work = add_watermark(work)

    for quality in range(85, 20, -10):
        buf = io.BytesIO()
        work.save(buf, format="JPEG", quality=quality, optimize=True)
        if buf.tell() <= max_bytes:
            return buf.getvalue(), work

    work.thumbnail((640, 640))
    buf = io.BytesIO()
    work.save(buf, format="JPEG", quality=40, optimize=True)
    return buf.getvalue(), work


def make_thumbnail(img: Image.Image) -> bytes:
    thumb = img.convert("RGB")
    thumb.thumbnail((256, 256))
    buf = io.BytesIO()
    thumb.save(buf, format="JPEG", quality=80, optimize=True)
    return buf.getvalue()


def process_s3_object(bucket: str, key: str) -> None:
    if not key.lower().endswith(ALLOWED_EXTS):
        raise ValueError(f"Unsupported image format: {key}")

    obj = s3.get_object(Bucket=bucket, Key=key)
    raw_bytes = obj["Body"].read()

    with Image.open(io.BytesIO(raw_bytes)) as img:
        resized_bytes, resized_img = compress_to_limit(img)
        thumb_bytes = make_thumbnail(img)

    base = os.path.splitext(os.path.basename(key))[0]
    image_id = str(uuid.uuid4())
    resized_key = f"resized/{base}-{image_id[:8]}.jpg"
    thumb_key = f"thumbnails/{base}-{image_id[:8]}.jpg"

    s3.put_object(Bucket=OUT_BUCKET, Key=resized_key, Body=resized_bytes, ContentType="image/jpeg")
    s3.put_object(Bucket=OUT_BUCKET, Key=thumb_key, Body=thumb_bytes, ContentType="image/jpeg")

    table = dynamodb.Table(TABLE_NAME)
    item = {
        PK_NAME: image_id,
        "original_key": key,
        "resized_key": resized_key,
        "thumbnail_key": thumb_key,
        "original_bytes": len(raw_bytes),
        "resized_bytes": len(resized_bytes),
        "dimensions": f"{resized_img.width}x{resized_img.height}",
        "status": "PROCESSED",
        "processed_at": datetime.now(timezone.utc).isoformat(),
    }
    table.put_item(Item=item)

    sns.publish(
        TopicArn=SNS_TOPIC_ARN,
        Subject="Image Processed Successfully",
        Message=json.dumps(item),
    )


def lambda_handler(event, context):
    for sqs_record in event.get("Records", []):
        body = json.loads(sqs_record["body"])
        if body.get("Event") == "s3:TestEvent":
            continue
        for s3_record in body.get("Records", []):
            bucket = s3_record["s3"]["bucket"]["name"]
            key = unquote_plus(s3_record["s3"]["object"]["key"])
            process_s3_object(bucket, key)
    return {"statusCode": 200}
