# LangGraph Research Assistant

A terminal research assistant that answers questions about warehouse inventory using local summaries of the Odoo 18.0 documentation. It searches and reads the source collection, cites the original documentation, and saves conversation history and retrieved evidence in SQLite.

The [architecture write-up](ARCHITECTURE.md) includes the graph diagram, design trade-offs, and lessons from the live demo.

## Setup

Open the project folder in PowerShell. The dependencies require Python 3.11 or newer. The live Gemini demo ran on Python 3.12, and a Python 3.14 smoke test passed with SQLite and simulated Gemini replies. Use Python 3.12 if you want the same setup as the live demo. The assistant needs internet access to call Gemini.

~~~powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
~~~

If you have multiple versions installed on Windows and want to select Python 3.12, create the environment with `py -3.12 -m venv .venv`.

### Get a Gemini API key

This project was tested with Gemini 3.5 Flash-Lite (`gemini-3.5-flash-lite`) on Google's free tier. Each reviewer uses their own API key from a project with free-tier access. Keep the key private and set it locally through the environment variable below. Usage is subject to Google's free-tier limits. [Model pricing and free-tier details](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite)

1. Sign in with your Google account and open the [Google AI Studio API Keys page](https://aistudio.google.com/api-keys).
2. Copy your default key if one is listed. Otherwise, choose **Create API key** and select or create a project. Use a project marked **Free tier** to run the demo without paid billing.
3. Run the command below, then paste the key at the masked prompt. The app reads `GOOGLE_API_KEY` from the current PowerShell session. Repeat this step when opening a new terminal.

~~~powershell
$env:GOOGLE_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'Paste your Gemini API key' -AsSecureString)).Password
~~~

To start an interactive conversation, omit the question. Type `exit` to close the app.

~~~powershell
.\.venv\Scripts\python.exe app.py --thread warehouse
~~~

By default, the app stores checkpoints in `research.sqlite3` beside [app.py](app.py). Use the same database and thread ID to resume a conversation. A new thread ID starts a separate conversation. Without `--thread`, the app uses `terminal` as the ID.

## Demo

### 1. Research a question with both tools

~~~powershell
$demoThread = "warehouse-" + [guid]::NewGuid().ToString("N")
$demoQuestion = "How do I run a cycle count and handle an inventory discrepancy?"
.\.venv\Scripts\python.exe app.py --thread $demoThread $demoQuestion
~~~

Look for `Route: search`, followed by the `search_sources` and `fetch_document` traces. The answer should cite the cycle counts and inventory adjustments documents. The process exits after printing the answer.

### 2. Continue after restarting

From the same PowerShell session, start a new Python process with the same thread ID.

~~~powershell
.\.venv\Scripts\python.exe app.py --thread $demoThread "Turn that into a three-step checklist."
~~~

Look for `Route: reuse` and a cited checklist. The follow-up uses the earlier context and evidence saved in SQLite.

### 3. Recover when a document is missing

Copy the catalog and the cycle counts summary into a temporary directory. The copied catalog still points to the inventory adjustments summary, so Search can find that entry and Fetch will report its file as missing.

~~~powershell
$demoCorpus = Join-Path ([System.IO.Path]::GetTempPath()) ("research-demo-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $demoCorpus | Out-Null
Copy-Item -LiteralPath @(".\sources\catalog.json", ".\sources\cycle_counts.md") -Destination $demoCorpus
$demoDb = Join-Path $demoCorpus "recovery.sqlite3"
.\.venv\Scripts\python.exe app.py --db $demoDb --thread missing-doc --catalog "$demoCorpus\catalog.json" $demoQuestion
~~~

Look for a partial answer that cites cycle counts and reports `Could not load inventory_adjustments (FileNotFoundError).`

## How it works

- **Planner** uses Gemini to choose whether to search, reuse saved evidence, or ask a clarification question.
- **Search** matches the query against the catalog’s titles and keywords. If it finds matches, **Fetch** reads those summaries and records any file errors. With no matches, the graph goes directly to Responder.
- **Responder** uses Gemini to draft an answer from the evidence available on that turn. Python validates the citation IDs and formats the source links using catalog URLs.

The source collection covers two Odoo inventory topics. Citation validation checks whether the cited source was available to the model. Readers can follow the links to verify individual claims.

| File | Role |
| --- | --- |
| [app.py](app.py) | Terminal input, node traces, and SQLite connection |
| [research_graph.py](research_graph.py) | Graph, routing, state, and citation validation |
| [gemini.py](gemini.py) | Gemini model name, prompts, and response schemas |
| [tools.py](tools.py) | Catalog search and local document retrieval |
| [sources/catalog.json](sources/catalog.json) | Source IDs, keywords, local file paths, and original URLs |
