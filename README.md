# RAG Chatbot — PDF Question & Answer with Ollama

A production-ready Retrieval-Augmented Generation (RAG) chatbot that lets you upload PDF documents and ask questions answered by a local LLM using relevant document context.

**Stack:** Flask · LangChain · FAISS · Ollama · PyPDF

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

---

## Features

- **PDF Upload & Indexing** — Drag-and-drop or browse to upload multiple PDFs. Each is automatically chunked, embedded, and indexed into FAISS.
- **RAG Q&A** — Ask questions and get answers grounded in your documents, with source citations (document name + page number).
- **Session Isolation** — Each browser tab gets its own session with separate documents and vector store.
- **Responsive UI** — Clean chat interface with mobile sidebar, markdown rendering, loading indicators, and toast notifications.
- **100 % Local** — All processing runs on your machine via Ollama. No data leaves your computer.

---

## Prerequisites

| Dependency | Version | Installation |
|------------|---------|-------------|
| Python | 3.10+ | [python.org](https://www.python.org/downloads/) |
| Ollama | Latest | [ollama.com](https://ollama.com/download) |

---

## Setup & Run

### 1. Install & Start Ollama

```bash
# Install Ollama (Windows — download the installer from https://ollama.com/download)
# Or on macOS / Linux:
curl -fsSL https://ollama.com/install.sh | sh

# Start the Ollama service (it may auto-start after install)
ollama serve
```

### 2. Pull the Required Models

```bash
# LLM for chat (3.2 B parameters — fast, runs on most hardware)
ollama pull llama3.2

# Embedding model for document vectorization
ollama pull nomic-embed-text
```

> **Tip:** To use a different LLM (e.g. `mistral`, `llama3.1`), set the `OLLAMA_LLM_MODEL` env var before starting the Flask app.

### 3. Set Up the Python Environment

```bash
cd rag-chatbot

# Create a virtual environment
python -m venv venv

# Activate it
# Windows:
venv\Scripts\activate
# macOS / Linux:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 4. Run the Application

```bash
python app.py
```

The app starts at **http://localhost:5000**. Open it in your browser.

---

## Usage

1. **Upload PDFs** — Use the sidebar to drag-and-drop or browse for PDF files. Wait for the status badge to change from "Processing" to "Indexed".
2. **Ask Questions** — Type a question in the chat input. The app retrieves relevant chunks from your documents and sends them with your question to the LLM.
3. **Read Answers** — The assistant's response includes source citations showing which document and page the information came from.
4. **Upload More** — Add more PDFs at any time. They're merged into the same index, and future queries search across all documents.

---

## Configuration

All settings can be overridden with environment variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server URL |
| `OLLAMA_LLM_MODEL` | `llama3.2` | Chat model name |
| `OLLAMA_EMBED_MODEL` | `nomic-embed-text` | Embedding model name |
| `FLASK_SECRET_KEY` | `dev-secret-change-in-production` | Flask session secret |

Example:

```bash
set OLLAMA_LLM_MODEL=mistral
python app.py
```

---

## Project Structure

```
rag-chatbot/
├── app.py                  # Flask backend — routes, LangChain pipeline, FAISS management
├── requirements.txt        # Python dependencies
├── README.md               # This file
├── templates/
│   └── index.html          # Single-page frontend
├── static/
│   ├── css/
│   │   └── style.css       # All styles (no framework)
│   └── js/
│       └── app.js          # Frontend logic — uploads, chat, state management
├── uploads/                # Uploaded PDFs (created at runtime, gitignored)
└── faiss_stores/           # Persisted FAISS indexes (created at runtime, gitignored)
```

---

## Production Notes

- **Server:** Replace `python app.py` with `gunicorn -w 4 app:app` (Linux/macOS) for production workloads.
- **Session store:** The in-memory session store (`sessions` dict) resets on restart. For persistence, swap in Redis or a database.
- **File cleanup:** Uploaded files persist in `uploads/`. Add a cron job or background task to purge old sessions.
- **Security:** Set a strong `FLASK_SECRET_KEY`, enable HTTPS, and consider adding authentication.

---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| "Connection refused" errors | Make sure `ollama serve` is running |
| Very slow embedding | First run downloads model weights. Subsequent runs are faster. Try a smaller model if hardware is limited. |
| "No extractable text" | The PDF may be scanned images. Use an OCR-capable loader instead. |
| Port 5000 in use | Set `app.run(port=5001)` or kill the conflicting process |
