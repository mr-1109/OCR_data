# Hindi Voter PDF to Excel Extractor

FastAPI + Next.js application for extracting voter data from Hindi electoral-roll PDFs and exporting the results to Excel.

It supports two workflows:
- Single PDF upload from the web UI
- Local folder processing for multiple PDFs, one by one

## What The App Does

For each supported voter-list PDF, the app:
- finds pages that match the target voter-card layout
- extracts voter-level fields from each card
- extracts header-level fields from each page
- extracts `HNO` using a dedicated high-accuracy path
- writes the results to Excel

Current extracted columns:
- `VOTER_ID`
- `IDCARD_NO`
- `VNAME`
- `FNAME`
- `HNO`
- `AGE`
- `SEX`
- `AC_NO`
- `SECTION_NO`
- `PART_NO`
- `AREACOLONY`
- `RELATION`
- `RELATION_TYPE`

## Tech Stack

Frontend:
- Next.js 15
- React 19
- Material UI 6
- Axios

Backend:
- FastAPI
- PyMuPDF
- OpenCV
- Tesseract OCR
- EasyOCR
- pdf2image
- pandas
- openpyxl

## Requirements

You need these installed before running the app:
- Python 3.10+
- Node.js 18+
- Tesseract OCR with Hindi language data
- Poppler utilities for `pdf2image`

### macOS

```bash
brew install tesseract tesseract-lang poppler
```

### Ubuntu / Debian

```bash
sudo apt update
sudo apt install -y tesseract-ocr tesseract-ocr-hin poppler-utils
```

### Verify OCR setup

```bash
tesseract --list-langs
```

Expected languages should include at least:
- `eng`
- `hin`

Also verify Poppler:

```bash
pdftoppm -h
```

## Project Structure

```text
ocr_all/
├── README.md
├── backend/
│   ├── main.py
│   ├── requirements.txt
│   └── extractor/
│       ├── excel_writer.py
│       ├── image_preprocess.py
│       ├── page_classifier.py
│       ├── parser.py
│       ├── pdf_renderer.py
│       ├── text_parser.py
│       └── utils.py
├── frontend/
│   ├── package.json
│   ├── app/
│   ├── components/
│   └── lib/
└── .gitignore
```

## Setup

### 1. Clone the repository

```bash
git clone <your-repo-url>
cd ocr_all
```

### 2. Set up the backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

If you are on Windows:

```bash
.venv\Scripts\activate
```

### 3. Set up the frontend

```bash
cd ../frontend
npm install
```

## Run The App

Open two terminals.

### Terminal 1: Backend

```bash
cd backend
source .venv/bin/activate
uvicorn main:app --host 127.0.0.1 --port 8002
```

Backend URL:
- `http://127.0.0.1:8002`

FastAPI docs:
- `http://127.0.0.1:8002/docs`

### Terminal 2: Frontend

```bash
cd frontend
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8002 npm run dev
```

Frontend URL:
- `http://localhost:3000`

## Environment Variables

### Frontend

| Variable | Default | Purpose |
|---|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | `http://127.0.0.1:8002` | Backend base URL used by the frontend |

### Backend

| Variable | Default | Purpose |
|---|---|---|
| `TESSERACT_CMD` | system `PATH` | Optional custom path to the Tesseract binary |

## How To Use

### Single PDF mode

1. Start backend and frontend.
2. Open `http://localhost:3000`.
3. Upload one PDF.
4. Start extraction.
5. Wait for progress and ETA.
6. Download the generated Excel file.

This flow uses the existing async extraction job system and does not modify your source PDF.

### Folder processing mode

The app also supports processing every PDF inside a local folder.

How it works:
1. Click `Choose Folder` in the folder-processing section.
2. Select a local folder that contains PDF files.
3. Click `Process Folder`.
4. The app processes each PDF one by one.
5. For every successful file, it saves an Excel file and moves the PDF to a processed folder.

If your input folder is:

```text
/path/inbox/
```

The app automatically creates these sibling folders:

```text
/path/inbox_extracted_excel/
/path/inbox_processed_pdf/
```

Behavior:
- Excel output file name matches the PDF file name stem
- Example: `roll_01.pdf` -> `roll_01.xlsx`
- Successful PDFs are moved into `/path/inbox_processed_pdf/`
- Failed PDFs remain in the original input folder
- Folder scan is non-recursive: only PDFs directly inside the selected folder are processed

Important note:
- The `Choose Folder` button uses a native folder picker opened by the backend
- This works only when the backend is running locally on a machine with GUI access
- On macOS it uses the native picker through AppleScript
- On other desktop environments it falls back to `tkinter` if available

## Screenshots

For a GitHub-ready README, keep screenshots in a dedicated docs folder instead of using debug artifacts from the app runtime.

Recommended location:

```text
docs/screenshots/
```

Recommended screenshots to add:
- `single-upload.png` - main page with the single PDF upload workflow
- `single-progress.png` - extraction in progress with progress bar and ETA
- `folder-processing.png` - folder picker, folder progress, and summary table
- `output-excel.png` - example Excel output showing populated fields such as `HNO` and `PART_NO`

If you add those files later, embed them in this section with markdown like:

```md
![Single PDF Upload](docs/screenshots/single-upload.png)
![Extraction Progress](docs/screenshots/single-progress.png)
![Folder Processing](docs/screenshots/folder-processing.png)
![Excel Output](docs/screenshots/output-excel.png)
```

## API Endpoints

### Health

| Endpoint | Method | Description |
|---|---|---|
| `/health` | `GET` | Health check |

### Single PDF extraction

| Endpoint | Method | Description |
|---|---|---|
| `/extract-jobs` | `POST` | Start async extraction job for one uploaded PDF |
| `/extract-jobs/{job_id}` | `GET` | Poll single-PDF job status, progress, ETA, and summary |
| `/extract-jobs/{job_id}/download` | `GET` | Download the generated Excel for a completed async job |
| `/extract-json` | `POST` | Synchronous extraction to JSON |
| `/extract` | `POST` | Synchronous extraction to Excel |

### Folder processing

| Endpoint | Method | Description |
|---|---|---|
| `/extract-folder-picker` | `GET` | Open the native folder picker and return the selected path |
| `/extract-folder-jobs` | `POST` | Start folder processing job |
| `/extract-folder-jobs/{job_id}` | `GET` | Poll folder job status, per-file progress, ETA, and file results |

## Output Columns

| Column | Meaning |
|---|---|
| `VOTER_ID` | Number shown in the card number box |
| `IDCARD_NO` | EPIC / voter card ID |
| `VNAME` | Voter name |
| `FNAME` | Father or husband name only |
| `HNO` | House number |
| `AGE` | Age |
| `SEX` | Gender |
| `AC_NO` | Assembly constituency number |
| `SECTION_NO` | Section number |
| `PART_NO` | Part number from page header (`भाग संख्या`) |
| `AREACOLONY` | Area / colony / locality text from page header |
| `RELATION` | Same person name as `FNAME` |
| `RELATION_TYPE` | `father` or `husband` |

Notes:
- `HNO` values normalize Devanagari digits to English digits where possible
- `PART_NO` is extracted from the page header on the top-right side

## How Extraction Works

High-level backend flow:
1. Render pages from the input PDF
2. Classify whether each page matches the target voter-card layout
3. Extract page header fields such as `AC_NO`, `SECTION_NO`, `PART_NO`, and `AREACOLONY`
4. Detect voter cards and extract card-level fields
5. Run dedicated `HNO` extraction using a separate high-accuracy path
6. Merge row data and write Excel output

### HNO logic

`HNO` uses a dedicated path because it is more error-prone than the other fields.

Current approach:
- render the source page at `400 DPI` using `pdf2image`
- detect voter cards on that page with OpenCV
- crop the `गृह संख्या` line from each card
- refine the crop using EasyOCR label anchoring when available
- OCR the crop using Tesseract and EasyOCR
- choose the final value using comparison rules
- map the HNO values back into the main extracted rows

This is separate from the main card-extraction path to improve HNO accuracy while keeping the rest of the app behavior unchanged.

## Operational Notes

- First run may take longer because OCR dependencies can initialize models and caches
- The backend stores async single-file Excel outputs in `backend/.job_output/`
- Folder-processing outputs are written next to the selected input folder, not inside the repo
- The frontend expects the backend to be reachable from `localhost` or `127.0.0.1`

## Troubleshooting

### Tesseract not found

Symptom:
- backend returns an error about Tesseract not being installed or not on `PATH`

Fix:
- install Tesseract
- verify with `tesseract --version`
- if needed, set `TESSERACT_CMD` to the full binary path

### Hindi OCR is poor or empty

Check:
- `tesseract --list-langs` includes `hin`
- the input PDF is readable and not heavily degraded
- Poppler is installed correctly for `pdf2image`

### Folder picker does not open

Possible causes:
- backend is running on a headless machine
- GUI access is not available
- `osascript` or `tkinter` is not available on the system

Workaround:
- run the backend locally on a desktop session

### No PDFs found in folder mode

The folder job only scans files directly inside the selected folder.
Subfolders are ignored.

### Port conflict

If port `8002` or `3000` is already in use, start the service on a different port and update the frontend backend URL accordingly.

## Files You Should Not Commit

These are generated or machine-local and should stay out of Git:
- virtual environments such as `.venv/` and `backend/.venv/`
- `frontend/node_modules/`
- `frontend/.next/`
- `backend/.job_output/`
- debug folders such as `debug_pages/` and `debug_hno/`
- generated Excel files
- generated folder-job output folders such as `*_extracted_excel/` and `*_processed_pdf/`

## License

Add your project license here if you plan to publish the repository.
