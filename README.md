# Video QC Clips and Excel Reports

A reviewer needs to see what happened around a flagged frame. This Python tool matches Baselight frame marks to Xytech work orders, cuts short review clips, and builds an Excel report with timecodes and thumbnail images.

## Project requirements

- Store work order locations and consecutive frame ranges in MongoDB. Match shots across different storage paths.
- Include up to four seconds of footage on either side of each marked range. Keep the clip within the source video.
- Capture a thumbnail at the midpoint of the flagged frames and embed it beside the location, range, and timecode.
- Support path watermarks and optional Vimeo uploads with a CSV of video links and statuses.

## Run locally

Use Python 3.14, MongoDB, and FFmpeg with `ffmpeg` and `ffprobe` on your PATH. The sample uses a synthetic eight-second video with an audio track and two text files describing a fictional shot.

The import replaces the contents of the `baselight`, `xytech`, and `workfolders` collections in `video_qc_demo`. Use a dedicated demo database. The connection defaults to `localhost:27017` and accepts a `MONGO_URI` override.

```sh
python -m pip install -r requirements.txt
ffmpeg -f lavfi -i testsrc2=size=640x360:rate=24 -f lavfi -i sine=frequency=440 -t 8 -c:v libx264 -c:a aac sample.mp4
python main.py --baselight baselight.txt --xytech workorder.txt --process sample.mp4 --output report.xlsx
```

Open `report.xlsx` and compare the two rows with the files in `clips/` and `thumbnails/`. Add `--watermark` to print both source paths on each clip. Local processing requires no Vimeo account.

## QA checks

At 24 fps, each four-second handle adds 96 frames. The sample tests both ends of a 192-frame video. The end value is the cut point.

| Flagged frames | Clip boundaries | Timecode range | Check |
| --- | --- | --- | --- |
| 12–14 | 0–110 | `00:00:00:00–00:00:04:14` | The start stops at frame zero. |
| 144 | 48–192 | `00:00:02:00–00:00:08:00` | The end stops at eight seconds. |

Both rows should contain an image from the marked shot. The timecodes are relative to the start of the file. Use constant, whole-number frame rates and a source with an audio track for this demo.

## Optional Vimeo upload

Set `ACCESS_TOKEN`, `CLIENT_ID`, and `CLIENT_SECRET` in your local environment or an untracked `.env` file. Adding `--upload` sends each clip and its thumbnail to Vimeo and writes the returned video listing to `vimeo_csv.csv`. Check that the media and any watermarked paths are suitable for sharing before enabling uploads.
