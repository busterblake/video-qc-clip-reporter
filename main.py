import argparse
import csv
import os
import re
import time

import ffmpeg
import openpyxl
import vimeo
from dotenv import load_dotenv
from openpyxl.drawing.image import Image as XLImage
from pymongo import MongoClient

parser = argparse.ArgumentParser()
parser.add_argument("--baselight")
parser.add_argument("--xytech")
parser.add_argument("--process")
parser.add_argument("--output")
parser.add_argument("--watermark", action="store_true")
parser.add_argument("--upload", action="store_true")
parser.add_argument("--v", action="store_true")
args = parser.parse_args()

ffmpeg_path = "ffmpeg"
ffmpeg_probe_path = "ffprobe"

load_dotenv()
client = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017/"))
db = client["video_qc_demo"]
collection = db["xytech"]
collection2 = db["baselight"]
collection3 = db["workfolders"]

if args.upload:
    if not args.process or not all(
        os.getenv(key) for key in ("ACCESS_TOKEN", "CLIENT_ID", "CLIENT_SECRET")
    ):
        parser.error(
            "--upload requires --process and Vimeo credentials in the environment"
        )
    vimeo_client = vimeo.VimeoClient(
        token=os.getenv("ACCESS_TOKEN"),
        key=os.getenv("CLIENT_ID"),
        secret=os.getenv("CLIENT_SECRET"),
    )


def xytech_intake(path):
    with open(path, "r") as file:
        for line in file:
            if line.startswith("/"):
                collection.insert_one({"path": line.strip()})
                findwork(line.strip())


def baselight_intake(path):

    with open(path, "r") as file:
        temp = []
        for line in file:
            parts = line.split()

            framenums = []
            for framenum in parts[1:]:
                framenums.append(int(framenum))

            tempframes = framecondesor(framenums)
            for frames in tempframes:
                line_data = {"location": parts[0], "start": frames[0], "end": frames[1]}
                temp.append(line_data)

        temp.sort(key=lambda x: (x["location"], x["start"]))
        collection2.delete_many({})
        collection2.insert_many(temp)
        temp = []


def framecondesor(frames):

    condensed = []
    start = frames[0]
    end = frames[0]

    for i in range(1, len(frames)):
        if frames[i] == int(end) + 1:
            end = frames[i]
        else:
            if start == end:
                condensed.append([start, start])
            else:
                condensed.append([start, end])

            start = frames[i]
            end = frames[i]

    if start == end:
        condensed.append([start, start])
    else:
        condensed.append([start, end])

    return condensed


def get_time_codes(path, start, end):
    _, stderr = (
        ffmpeg.input(path)
        .filter("select", f"between(n,{start},{end})")
        .filter("showinfo")
        .output("pipe:", format="null")
        .run(cmd=ffmpeg_path, capture_stderr=True)
    )
    times = re.findall(r"time=(\d+:\d+:\d+\.\d+)", stderr.decode())
    return times


def video_info(path):
    probe = ffmpeg.probe(path, cmd=ffmpeg_probe_path)
    video_stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    frame_count = int(video_stream["nb_frames"])

    numerator, denominator = video_stream["avg_frame_rate"].split("/")
    fps = int(numerator) / int(denominator)

    start = probe.get("format", {}).get("tags", {}).get("timecode")
    if not start:
        for stream in probe["streams"]:
            if "timecode" in stream.get("tags", {}):
                start = stream["tags"]["timecode"]
                break
    if not start:
        start = "00:00:00:00"

    return frame_count, fps, start


def timecode_to_frames(tc, fps):
    h, m, s, f = map(int, tc.replace(";", ":").split(":"))
    return ((h * 3600) + (m * 60) + s) * fps + f


def frame_number_to_timecode(frame, fps):
    fps = round(fps)
    frame = int(frame)
    h = frame // (3600 * fps)
    m = (frame // (60 * fps)) % 60
    s = (frame // fps) % 60
    f = frame % fps
    return f"{h:02d}:{m:02d}:{s:02d}:{f:02d}"


def add_handles(start, end, fps, max_frames, handle_seconds=4):
    handle_frames = handle_seconds * fps
    new_start = max(0, start - handle_frames)
    new_end = min(max_frames, end + handle_frames)
    return new_start, new_end


def process(path):
    frame_count, fps, _ = video_info(path)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "project output"

    for col, width in zip("ABCD", (52, 20, 32, 18)):
        ws.column_dimensions[col].width = width
    ws.append(["xytech", "range", "timecode", "thumbnail"])

    os.makedirs("thumbnails", exist_ok=True)
    os.makedirs("clips", exist_ok=True)
    row_num = 2  # Row 1 is the header
    uploaded_count = 0

    for doc in collection3.find():
        bl_path = doc["bl_path"]
        xy_path = doc["xy_path"]

        for doc2 in collection2.find({"location": bl_path}):
            mark_start = doc2["start"]
            mark_end = doc2["end"]

            if mark_start >= frame_count:
                break
            h_start, h_end = add_handles(mark_start, mark_end, fps, frame_count)
            tc_start = frame_number_to_timecode(h_start, fps)
            tc_end = frame_number_to_timecode(h_end, fps)

            ws.append(
                [xy_path, f"{int(h_start)}-{int(h_end)}", f"{tc_start}-{tc_end}", ""]
            )

            thumbnail_path = f"thumbnails/thumb_{row_num}.png"
            mid_frame = (mark_start + mark_end) // 2
            create_thumbnail(path, mid_frame, fps, thumbnail_path)
            img = XLImage(thumbnail_path)
            ws.add_image(img, f"D{row_num}")
            ws.row_dimensions[row_num].height = 60

            clip_path = f"clips/clip_{row_num}_{int(h_start)}-{int(h_end)}.mp4"
            clip(
                path,
                h_start,
                h_end,
                fps,
                clip_path,
                bl_path=bl_path,
                xy_path=xy_path,
                watermark=args.watermark,
            )
            if args.upload:
                uri = vimeo_client.upload(
                    clip_path,
                    data={
                        "name": f"Clip {row_num} ({int(h_start)}-{int(h_end)})",
                    },
                )
                vimeo_client.upload_picture(uri, thumbnail_path, activate=True)
                print(f"{clip_path} -> {uri}")
                uploaded_count += 1
                time.sleep(100)
            row_num += 1

    if args.upload:
        vimeo_csv(vimeo_client)

    if args.output:
        wb.save(args.output)


def create_thumbnail(path, frame_num, fps, img_path):

    timestamp = frame_num / fps

    (
        ffmpeg.input(path, ss=timestamp)
        .filter("scale", 96, 74)
        .output(img_path, vframes=1)
        .overwrite_output()
        .run(cmd=ffmpeg_path, quiet=True)
    )


def findwork(path):
    base = findbase(path)
    if not base:
        return
    paths = path.split("/")
    paths.pop(0)

    path2 = "/".join(map(str, paths[paths.index(base) :]))

    if collection2.find_one({"location": {"$regex": re.escape("/" + path2) + "$"}}):
        print(
            collection2.find_one(
                {"location": {"$regex": re.escape("/" + path2) + "$"}}
            )["location"]
        )

        insert = {
            "xy_path": path,
            "bl_path": collection2.find_one(
                {"location": {"$regex": re.escape("/" + path2) + "$"}}
            )["location"],
        }
        collection3.insert_one(insert)


def findbase(path):
    xy_parts = path.split("/")
    xy_parts.pop(0)
    if args.v:
        print(xy_parts)
    base = ""
    for location in collection2.distinct("location"):
        parts = location.strip("/").split("/")
        for folder in xy_parts:
            if folder in parts:
                return folder
    return base


def clip(path, h_start, h_end, fps, out_path, bl_path="", xy_path="", watermark=False):
    start = h_start / fps
    duration = (h_end - h_start) / fps

    stream = ffmpeg.input(path, ss=start, t=duration)
    video = stream.video
    audio = stream.audio

    if watermark:
        video = video.drawtext(
            text=bl_path,
            fontsize=28,
            fontcolor="white",
            x="10",
            y="10",
            boxcolor="black",
            boxborderw=8,
        )
        video = video.drawtext(
            text=xy_path,
            fontsize=28,
            fontcolor="white",
            x="10",
            y="50",
            box=1,
            boxcolor="black@0.5",
            boxborderw=8,
        )
    ffmpeg.output(video, audio, out_path).overwrite_output().run(
        cmd=ffmpeg_path, quiet=True
    )


def vimeo_csv(client, csv_path="vimeo_csv.csv"):
    response = client.get("/me/videos", params={"fields": "name,uri,link,status"})
    videos = response.json().get("data", [])

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Title", "URI", "Public link", "Status"])
        for v in videos:
            writer.writerow(
                [
                    v.get("name", ""),
                    v.get("uri", ""),
                    v.get("link", ""),
                    v.get("status", ""),
                ]
            )


if args.baselight:
    baselight_intake(args.baselight)
if args.xytech:
    collection.drop()
    collection3.drop()
    xytech_intake(args.xytech)
if args.process:
    process(args.process)
