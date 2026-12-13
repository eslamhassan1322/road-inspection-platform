# REST API

The platform's HTTP surface. It runs the same model and writes the same records as
the Streamlit application, because it calls the same functions in `app/` rather
than a second copy of them.

## What it is, and what it is not

It is a documented API over the real engine: run the trained checkpoint on an
image, store the inspection, read it back, download the report the web app would
have printed.

It is **not** a multi-user product yet. There are no user accounts, no roles and no
per-page permissions. Access is a set of API keys with two scopes, and every record
written over HTTP carries the label of the key that wrote it in `created_by`. That
is deliberate: the five-role model in the specification needs a real user store, and
a half-built permission system is worse than an honest small one.

## Start it

```bash
# 1. a key. This prints it once; keep it out of the repository.
python -m api.mint_key --label inspector
#    python -m api.mint_key --label viewer --scopes read     # read-only client

# 2. the environment
export RIP_API_KEYS="inspector:read+write:THE-KEY-IT-PRINTED"
export RIP_DB_PATH=data/app/inspections.db          # optional, this is the default
export RIP_WEIGHTS_PATH=weights/best.pt             # optional, the default search finds it

# 3. serve
uvicorn --factory api.main:create_app --host 127.0.0.1 --port 8000
```

`--factory` matters: the application is built at startup, not at import, so a
missing key is a loud failure at launch instead of a silent half-working server.

Open <http://127.0.0.1:8000/docs> for the generated documentation and
<http://127.0.0.1:8000/openapi.json> for the schema.

### Environment variables

| Variable | Meaning |
| --- | --- |
| `RIP_API_KEYS` | `label:scopes:secret`, comma-separated. Scopes are `read` and `write`, joined with `+`. **Required** unless you set the next one. |
| `RIP_ALLOW_ANONYMOUS` | `1` runs with no key at all. Only for a local demo. `/health` reports `auth_mode: "anonymous"` so a client can see it. |
| `RIP_DB_PATH` | Database file. Default: `data/app/inspections.db`, the same one the web app uses. |
| `RIP_WEIGHTS_PATH` | Checkpoint to load. Default: the normal search order in `app/config.py`, which finds `weights/best.pt`. |
| `RIP_CONF`, `RIP_IOU` | Default thresholds. Defaults: 0.25 and 0.45. |
| `RIP_IMGSZ` | Inference image size. Default 640. |
| `RIP_MAX_UPLOAD_MB` | Upload cap in megabytes. Default 25. |

With no key and no `RIP_ALLOW_ANONYMOUS`, the API refuses to start and says why.
That is on purpose: an inspection API that is open because a variable was forgotten
is worse than one that will not boot.

## Authentication

Every endpoint except `/health` needs a key:

```bash
curl -H "Authorization: Bearer $KEY" http://127.0.0.1:8000/api/v1/summary
```

* missing or unknown key → `401`
* a valid key without the needed scope → `403`, and the message names the scope
* `/health` is open and carries no paths or secrets, so a monitor can poll it

Keys are compared with a constant-time comparison, and `ApiKey.__repr__` never
prints the secret, so a traceback cannot leak it into a log.

## Endpoints

| Method | Path | Scope | What it does |
| --- | --- | --- | --- |
| GET | `/health` | none | Status, version, auth mode, whether the model can load. |
| GET | `/api/v1/model` | read | Which checkpoint is loaded, its SHA-256, its classes, and the committed metrics file. |
| POST | `/api/v1/analyze` | write | Run the model on one image and store the inspection. |
| GET | `/api/v1/inspections` | read | Stored inspections, newest first, with filters. |
| GET | `/api/v1/inspections/{id}` | read | One inspection with its detections, as stored, plus `video_tracks`: one row per tracked defect when the record came from a clip (empty for a photo). |
| GET | `/api/v1/inspections/{id}/image/{original\|annotated}` | read | The stored JPEG, when the record kept one. |
| GET | `/api/v1/inspections/{id}/report?format=json\|csv\|pdf` | read | The same report the web app builds. |
| GET | `/api/v1/summary` | read | The dashboard aggregates, from the same SQL. |
| GET | `/api/v1/defects/open` | read | The open-defect register, oldest first. |
| GET | `/api/v1/surveys` | read | Survey passes along a road. |
| GET | `/api/v1/surveys/{id}` | read | One survey with its inspections and its computed summary. |

### Run the model on an image

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/analyze \
  -H "Authorization: Bearer $KEY" \
  -F "file=@road.jpg" \
  -F "location=Ring Road, Cairo" \
  -F "road_type=highway" \
  -F "keep_image=true"
```

Form fields: `file` (required), `conf`, `iou`, `location`, `road_type`
(`local`, `arterial`, `highway`), `district`, `latitude`, `longitude`,
`gps_source`, `gps_accuracy_m`, `gps_fixed_at`, `segment_id`, `survey_id`,
`survey_position`, `keep_image`.

The response is the stored record's essentials: the inspection id, its report
reference, the severity with its reasons, the priority with the road-type
multiplier, every detection with its box and its `confidence_band` (High, Medium or
Low - how sure the detector was about that box, not a risk score), and `created_by`.

`201` on success, with `Location: /api/v1/inspections/{id}`. `415` for a file that
is not an accepted image, `413` when it is over the size cap, `422` for a bad
threshold, road type or coordinate, `503` when the checkpoint cannot load.

### Coordinates are never invented

A coordinate is stored in exactly two cases:

1. the caller sends `latitude` and `longitude` **and** says where they came from
   with `gps_source` (`manual` or `device`); or
2. the photo's own EXIF block carries one, which is recorded as `gps_source: exif`.

Send one without the other, or a coordinate without `gps_source`, and the request
is refused with `422`. Exactly `0,0` is refused too: it is what a device sends when
it has no fix. Nothing is ever geocoded from the `location` text.

A caller that knows how good its fix is should send `gps_accuracy_m` (metres, greater
than 0) and `gps_fixed_at` (ISO 8601, stored as UTC). When it does not, both are stored
as null and the response says so in `fix` - the one-line description of the coordinate,
its source, its accuracy and its fix time that the reports print too. An accuracy of
`0` or a negative one is refused, because a fix of unknown quality is not a fix of zero
metres. A photo whose own EXIF block carries a GPS accuracy or timestamp supplies them
without the caller sending anything.

### Filters on the list

`limit` (1-500, default 50), `severity` (`Low`, `Medium`, `High`), `class_code`,
`text` (substring of the location or source file name), `order` (`newest` or
`severity`), `since` and `until` (ISO 8601 date or timestamp, UTC, inclusive).

## Limits, stated plainly

* **No users, no roles.** Two scopes and a label. Do not run this on the open
  internet expecting per-user permissions.
* **One SQLite file, one process.** Concurrent writers serialise; there is no
  connection pool and no write queue. Fine for one inspector, not for a team.
* **No rate limiting.** A key can hammer `/analyze` as fast as the CPU allows.
* **No CORS.** A browser page on another origin cannot call it. Add
  `CORSMiddleware` with an explicit origin list if that is ever needed, not `*`.
* **Uploads are read into memory** and capped by `RIP_MAX_UPLOAD_MB`.
* **No pagination beyond `limit`.** There is no cursor or offset yet.
* **The write endpoints are not gated by roles.** That is the audit's objection to
  a write API, and the answer here is attribution (`created_by`) rather than a
  permission model that does not exist yet.

## Versioning

The path carries `v1`. Changes are additive within it: new optional form fields,
new fields in a response. A breaking change means `/api/v2`.

## Tests

`tests/test_api.py` covers authentication and scopes, the fail-closed
configuration, the upload limits, the coordinate rules, the stored record and its
attribution, all three report formats, and the read endpoints on an empty database.
Two of those tests run the real checkpoint, so they assert on what the model
actually returns rather than on a stub.

```bash
python -m pytest tests -q
```
