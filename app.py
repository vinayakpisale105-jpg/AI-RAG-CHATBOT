"""
RAG Chatbot Application — Flask Backend
========================================
A production-ready Retrieval-Augmented Generation chatbot that lets users
upload PDF documents and ask questions answered by an Ollama-hosted LLM
using relevant document context retrieved from a FAISS vector store.

Key integrations:
  • LangChain  — document loading, text splitting, prompt templates, chains
  • FAISS      — fast similarity search over document embeddings
  • Ollama     — local LLM inference and embedding generation
  • PyPDF      — PDF text extraction
"""

import os
import uuid
import shutil
import logging
import threading
from pathlib import Path
from datetime import datetime

from flask import Flask, request, jsonify, render_template, session
from flask_cors import CORS
from werkzeug.utils import secure_filename

from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_ollama import OllamaEmbeddings, ChatOllama
from langchain_community.vectorstores import FAISS
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser
from langchain_core.runnables import RunnablePassthrough

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Ollama connection — override with env vars in production
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_LLM_MODEL = os.getenv("OLLAMA_LLM_MODEL", "llama3.2")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")

# File handling
UPLOAD_FOLDER = Path("uploads")
FAISS_FOLDER = Path("faiss_stores")
MAX_FILE_SIZE_MB = 50
ALLOWED_EXTENSIONS = {"pdf"}

# Text splitting parameters
CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200

# Retrieval parameters
RETRIEVAL_K = 5  # Number of chunks to retrieve per query

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger("rag-chatbot")

# ---------------------------------------------------------------------------
# Flask App Factory
# ---------------------------------------------------------------------------

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "dev-secret-change-in-production")
CORS(app)

# Ensure working directories exist
UPLOAD_FOLDER.mkdir(exist_ok=True)
FAISS_FOLDER.mkdir(exist_ok=True)

# ---------------------------------------------------------------------------
# In-Memory Session Store
# ---------------------------------------------------------------------------
# Maps session_id → { "documents": { doc_id: {metadata} }, "vectorstore": FAISS | None }
# In production, replace with Redis / database-backed storage.

sessions: dict = {}
sessions_lock = threading.Lock()


def get_or_create_session(session_id: str) -> dict:
    """Return the session dict for *session_id*, creating it if needed."""
    with sessions_lock:
        if session_id not in sessions:
            sessions[session_id] = {
                "documents": {},       # doc_id → {name, size, status, path, error}
                "vectorstore": None,   # FAISS index (merged across all docs)
            }
            logger.info("Created new session %s", session_id)
        return sessions[session_id]


# ---------------------------------------------------------------------------
# Helpers — Ollama Clients
# ---------------------------------------------------------------------------

def get_embeddings() -> OllamaEmbeddings:
    """Instantiate the Ollama embedding model."""
    return OllamaEmbeddings(
        model=OLLAMA_EMBED_MODEL,
        base_url=OLLAMA_BASE_URL,
    )


def get_llm() -> ChatOllama:
    """Instantiate the Ollama chat model."""
    return ChatOllama(
        model=OLLAMA_LLM_MODEL,
        base_url=OLLAMA_BASE_URL,
        temperature=0.3,
    )


# ---------------------------------------------------------------------------
# Helpers — File Validation
# ---------------------------------------------------------------------------

def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def validate_file(file) -> str | None:
    """Return an error message string, or None if the file is valid."""
    if file is None or file.filename == "":
        return "No file provided."
    if not allowed_file(file.filename):
        return "Only PDF files are accepted."
    # Check size by seeking to end (works for Werkzeug FileStorage)
    file.seek(0, os.SEEK_END)
    size = file.tell()
    file.seek(0)
    if size > MAX_FILE_SIZE_MB * 1024 * 1024:
        return f"File exceeds {MAX_FILE_SIZE_MB} MB limit."
    return None


# ---------------------------------------------------------------------------
# Background Document Processing
# ---------------------------------------------------------------------------

def process_document(session_id: str, doc_id: str, filepath: str, filename: str):
    """
    Run in a background thread:
      1. Load PDF text via PyPDFLoader.
      2. Split into chunks with RecursiveCharacterTextSplitter.
      3. Embed chunks and upsert into the session's FAISS store.
      4. Update the document status in the session.
    """
    sess = get_or_create_session(session_id)
    try:
        logger.info("Processing document %s (%s)", doc_id, filename)

        # 1. Load -------------------------------------------------------
        loader = PyPDFLoader(filepath)
        pages = loader.load()

        if not pages:
            raise ValueError("PDF contains no extractable text.")

        # Tag every page with source metadata
        for page in pages:
            page.metadata["source"] = filename
            page.metadata["doc_id"] = doc_id

        # 2. Split ------------------------------------------------------
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=CHUNK_SIZE,
            chunk_overlap=CHUNK_OVERLAP,
            separators=["\n\n", "\n", ". ", " ", ""],
        )
        chunks = splitter.split_documents(pages)
        logger.info("Split %s into %d chunks", filename, len(chunks))

        if not chunks:
            raise ValueError("Document produced no text chunks after splitting.")

        # 3. Embed & store ----------------------------------------------
        embeddings = get_embeddings()

        new_store = FAISS.from_documents(chunks, embeddings)

        with sessions_lock:
            if sess["vectorstore"] is None:
                sess["vectorstore"] = new_store
            else:
                # Merge the new document's vectors into the existing store
                sess["vectorstore"].merge_from(new_store)

        # 4. Update status to 'indexed' ---------------------------------
        sess["documents"][doc_id]["status"] = "indexed"
        logger.info("Document %s indexed successfully", doc_id)

    except Exception as exc:
        logger.exception("Failed to process document %s", doc_id)
        sess["documents"][doc_id]["status"] = "error"
        sess["documents"][doc_id]["error"] = str(exc)


# ---------------------------------------------------------------------------
# RAG Prompt Template
# ---------------------------------------------------------------------------

RAG_PROMPT = ChatPromptTemplate.from_messages([
    ("system", (
        "You are a helpful AI assistant that answers questions based on the "
        "provided context documents. Follow these rules:\n"
        "1. Base your answer primarily on the provided context.\n"
        "2. If the context doesn't contain enough information, say so clearly "
        "   and supplement with your general knowledge, noting the distinction.\n"
        "3. Always cite which document(s) you used by referencing their filenames.\n"
        "4. Be concise, accurate, and well-structured.\n"
        "5. Use markdown formatting for clarity (bullet points, bold, headers)."
    )),
    ("human", (
        "Context from uploaded documents:\n"
        "---\n"
        "{context}\n"
        "---\n\n"
        "Question: {question}"
    )),
])


def format_docs(docs) -> str:
    """Format retrieved LangChain Documents into a single context string."""
    formatted = []
    for i, doc in enumerate(docs, 1):
        source = doc.metadata.get("source", "Unknown")
        page = doc.metadata.get("page", "?")
        formatted.append(
            f"[Source {i}: {source}, Page {int(page) + 1}]\n{doc.page_content}"
        )
    return "\n\n".join(formatted)


# ---------------------------------------------------------------------------
# Routes — Pages
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    """Serve the single-page frontend."""
    return render_template("index.html")


# ---------------------------------------------------------------------------
# Routes — API
# ---------------------------------------------------------------------------

@app.route("/api/upload", methods=["POST"])
def upload_file():
    """
    Accept a PDF upload, save it to disk, and kick off background processing.
    Returns the assigned document ID so the frontend can poll for status.
    """
    session_id = request.form.get("session_id")
    if not session_id:
        return jsonify({"error": "Missing session_id."}), 400

    file = request.files.get("file")
    error = validate_file(file)
    if error:
        return jsonify({"error": error}), 400

    # Persist the file
    doc_id = str(uuid.uuid4())
    filename = secure_filename(file.filename)
    session_dir = UPLOAD_FOLDER / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    filepath = session_dir / f"{doc_id}_{filename}"
    file.save(str(filepath))

    file_size = filepath.stat().st_size

    # Register in session state
    sess = get_or_create_session(session_id)
    sess["documents"][doc_id] = {
        "name": filename,
        "size": file_size,
        "status": "processing",  # processing → indexed | error
        "path": str(filepath),
        "error": None,
        "uploaded_at": datetime.utcnow().isoformat(),
    }

    # Process in background
    thread = threading.Thread(
        target=process_document,
        args=(session_id, doc_id, str(filepath), filename),
        daemon=True,
    )
    thread.start()

    logger.info("Upload accepted: %s (doc %s, session %s)", filename, doc_id, session_id)

    return jsonify({
        "doc_id": doc_id,
        "name": filename,
        "size": file_size,
        "status": "processing",
    }), 202


@app.route("/api/document-status/<doc_id>", methods=["GET"])
def document_status(doc_id: str):
    """
    Poll endpoint — returns the current processing status of a document.
    The frontend calls this every few seconds until status != 'processing'.
    """
    session_id = request.args.get("session_id")
    if not session_id:
        return jsonify({"error": "Missing session_id."}), 400

    sess = get_or_create_session(session_id)
    doc = sess["documents"].get(doc_id)
    if doc is None:
        return jsonify({"error": "Document not found."}), 404

    return jsonify({
        "doc_id": doc_id,
        "name": doc["name"],
        "size": doc["size"],
        "status": doc["status"],
        "error": doc.get("error"),
    })


@app.route("/api/documents", methods=["GET"])
def list_documents():
    """List all documents in the session."""
    session_id = request.args.get("session_id")
    if not session_id:
        return jsonify({"error": "Missing session_id."}), 400

    sess = get_or_create_session(session_id)
    docs = []
    for doc_id, meta in sess["documents"].items():
        docs.append({
            "doc_id": doc_id,
            "name": meta["name"],
            "size": meta["size"],
            "status": meta["status"],
            "error": meta.get("error"),
        })
    return jsonify({"documents": docs})


@app.route("/api/documents", methods=["DELETE"])
def clear_documents():
    """
    Remove all documents and the FAISS index for the session.
    Also deletes uploaded files from disk.
    """
    session_id = request.args.get("session_id")
    if not session_id:
        return jsonify({"error": "Missing session_id."}), 400

    sess = get_or_create_session(session_id)

    # Clean up files on disk
    session_dir = UPLOAD_FOLDER / session_id
    if session_dir.exists():
        shutil.rmtree(session_dir, ignore_errors=True)

    # Reset session state
    with sessions_lock:
        sess["documents"] = {}
        sess["vectorstore"] = None

    logger.info("Cleared all documents for session %s", session_id)
    return jsonify({"message": "All documents cleared."})


@app.route("/api/query", methods=["POST"])
def query():
    """
    Main Q&A endpoint.
      1. Retrieve top-K relevant chunks from FAISS.
      2. Build a RAG prompt with the context.
      3. Send to Ollama and return the answer + source references.
    """
    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    question = (data.get("question") or "").strip()

    if not session_id:
        return jsonify({"error": "Missing session_id."}), 400
    if not question:
        return jsonify({"error": "Please enter a question."}), 400

    sess = get_or_create_session(session_id)

    if sess["vectorstore"] is None:
        return jsonify({
            "error": "No documents have been indexed yet. Please upload a PDF first."
        }), 400

    try:
        # 1. Retrieve relevant chunks -----------------------------------
        retriever = sess["vectorstore"].as_retriever(
            search_type="similarity",
            search_kwargs={"k": RETRIEVAL_K},
        )
        retrieved_docs = retriever.invoke(question)

        if not retrieved_docs:
            return jsonify({
                "answer": "I couldn't find any relevant information in the uploaded documents.",
                "sources": [],
            })

        # 2. Build and invoke the RAG chain -----------------------------
        context_text = format_docs(retrieved_docs)

        chain = (
            {"context": lambda _: context_text, "question": RunnablePassthrough()}
            | RAG_PROMPT
            | get_llm()
            | StrOutputParser()
        )

        answer = chain.invoke(question)

        # 3. Collect unique source references ----------------------------
        sources = []
        seen = set()
        for doc in retrieved_docs:
            src = doc.metadata.get("source", "Unknown")
            page = doc.metadata.get("page")
            key = f"{src}:p{page}"
            if key not in seen:
                seen.add(key)
                sources.append({
                    "document": src,
                    "page": int(page) + 1 if page is not None else None,
                })

        logger.info(
            "Query answered (session %s): %s... → %d sources",
            session_id, question[:60], len(sources),
        )

        return jsonify({
            "answer": answer,
            "sources": sources,
        })

    except Exception as exc:
        logger.exception("Query failed for session %s", session_id)
        return jsonify({"error": f"Query processing failed: {exc}"}), 500


@app.route("/api/health", methods=["GET"])
def health():
    """
    Health-check that actively verifies Ollama is reachable
    and the required models are available.
    """
    import requests as http_requests

    # 1. Check Ollama is reachable
    try:
        resp = http_requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        resp.raise_for_status()
    except Exception:
        return jsonify({
            "status": "error",
            "error": f"Cannot connect to Ollama at {OLLAMA_BASE_URL}. "
                     f"Make sure Ollama is running (`ollama serve`).",
        }), 503

    # 2. Check required models are pulled
    available_models = [m["name"] for m in resp.json().get("models", [])]
    # Strip ":latest" tags for comparison
    available_base = {m.split(":")[0] for m in available_models}

    missing = []
    for model in [OLLAMA_LLM_MODEL, OLLAMA_EMBED_MODEL]:
        base = model.split(":")[0]
        if base not in available_base:
            missing.append(model)

    if missing:
        cmds = " && ".join(f"ollama pull {m}" for m in missing)
        return jsonify({
            "status": "error",
            "error": f"Missing Ollama model(s): {', '.join(missing)}. "
                     f"Run: {cmds}",
            "missing_models": missing,
        }), 503

    return jsonify({
        "status": "ok",
        "ollama_url": OLLAMA_BASE_URL,
        "llm_model": OLLAMA_LLM_MODEL,
        "embed_model": OLLAMA_EMBED_MODEL,
    })


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Development server — use gunicorn in production
    app.run(host="0.0.0.0", port=5000, debug=True)
