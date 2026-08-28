// State
const state = {
    sessionId: '',
    documents: [],
    messages: [],
    isProcessing: false
};

// DOM Elements
const els = {
    sidebar: document.getElementById('sidebar'),
    mobileMenuBtn: document.getElementById('mobileMenuBtn'),
    mobileCloseBtn: document.getElementById('mobileCloseBtn'),
    uploadZone: document.getElementById('uploadZone'),
    fileInput: document.getElementById('fileInput'),
    browseBtn: document.getElementById('browseBtn'),
    documentList: document.getElementById('documentList'),
    clearAllBtn: document.getElementById('clearAllBtn'),
    documentCount: document.getElementById('documentCount'),
    chatContainer: document.getElementById('chatContainer'),
    welcomeMessage: document.getElementById('welcomeMessage'),
    questionInput: document.getElementById('questionInput'),
    sendBtn: document.getElementById('sendBtn'),
    toastContainer: document.getElementById('toastContainer')
};

// Initialization
function init() {
    state.sessionId = generateUUID();
    const storedSession = sessionStorage.getItem('ragSessionId');
    if (storedSession) {
        state.sessionId = storedSession;
    } else {
        sessionStorage.setItem('ragSessionId', state.sessionId);
    }
    
    setupEventListeners();
    checkHealth();
}

// Check Ollama connectivity and model availability on page load
async function checkHealth() {
    try {
        const response = await fetch('/api/health');
        const data = await response.json();
        
        if (data.status !== 'ok') {
            showBanner(data.error || 'Ollama is not configured properly.');
        }
    } catch (error) {
        showBanner('Cannot connect to the backend server. Make sure the Flask app is running.');
    }
}

// Persistent warning banner at the top of the page
function showBanner(message) {
    // Remove existing banner if any
    const existing = document.getElementById('warningBanner');
    if (existing) existing.remove();
    
    const banner = document.createElement('div');
    banner.id = 'warningBanner';
    banner.className = 'warning-banner';
    banner.innerHTML = `
        <span>⚠️ ${message}</span>
        <button onclick="this.parentElement.remove()">✕</button>
    `;
    document.body.prepend(banner);
}

// Event Listeners
function setupEventListeners() {
    // Mobile Sidebar
    els.mobileMenuBtn.addEventListener('click', () => els.sidebar.classList.add('open'));
    els.mobileCloseBtn.addEventListener('click', () => els.sidebar.classList.remove('open'));
    
    // Drag and Drop
    els.uploadZone.addEventListener('dragover', (e) => {
        e.preventDefault();
        els.uploadZone.classList.add('dragover');
    });
    
    els.uploadZone.addEventListener('dragleave', (e) => {
        e.preventDefault();
        els.uploadZone.classList.remove('dragover');
    });
    
    els.uploadZone.addEventListener('drop', (e) => {
        e.preventDefault();
        els.uploadZone.classList.remove('dragover');
        if (e.dataTransfer.files.length > 0) {
            handleFiles(e.dataTransfer.files);
        }
    });
    
    // File Input
    els.browseBtn.addEventListener('click', () => els.fileInput.click());
    els.fileInput.addEventListener('change', (e) => {
        if (e.target.files.length > 0) {
            handleFiles(e.target.files);
        }
        // Reset input so the same file can be selected again
        els.fileInput.value = '';
    });
    
    // Clear All
    els.clearAllBtn.addEventListener('click', clearAllDocuments);
    
    // Chat Input
    els.questionInput.addEventListener('input', function() {
        this.style.height = 'auto';
        this.style.height = (this.scrollHeight) + 'px';
        els.sendBtn.disabled = this.value.trim().length === 0 || state.isProcessing;
    });
    
    els.questionInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            if (!els.sendBtn.disabled) {
                sendQuestion();
            }
        }
    });
    
    els.sendBtn.addEventListener('click', sendQuestion);
}

// File Handling
async function handleFiles(files) {
    for (let i = 0; i < files.length; i++) {
        const file = files[i];
        
        // Validate
        if (file.type !== 'application/pdf') {
            showToast(`File ${file.name} is not a PDF`, 'error');
            continue;
        }
        
        if (file.size > 50 * 1024 * 1024) {
            showToast(`File ${file.name} is too large (>50MB)`, 'error');
            continue;
        }
        
        // Upload
        await uploadDocument(file);
    }
}

async function uploadDocument(file) {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('session_id', state.sessionId);
    
    const tempId = 'temp-' + Date.now();
    const docState = {
        id: tempId,
        name: file.name,
        size: file.size,
        status: 'uploading'
    };
    
    state.documents.push(docState);
    renderDocuments();
    
    try {
        const response = await fetch('/api/upload', {
            method: 'POST',
            body: formData
        });
        
        if (!response.ok) throw new Error('Upload failed');
        
        const data = await response.json();
        
        // Update document state
        const index = state.documents.findIndex(d => d.id === tempId);
        if (index !== -1) {
            state.documents[index].id = data.doc_id || tempId;
            state.documents[index].status = 'processing';
            renderDocuments();
            
            showToast(`Uploaded ${file.name} successfully`, 'success');
            
            // Start polling
            pollDocumentStatus(state.documents[index].id);
        }
        
    } catch (error) {
        console.error('Error uploading file:', error);
        showToast(`Error uploading ${file.name}`, 'error');
        
        const index = state.documents.findIndex(d => d.id === tempId);
        if (index !== -1) {
            state.documents[index].status = 'error';
            renderDocuments();
        }
    }
}

async function pollDocumentStatus(docId) {
    const checkStatus = async () => {
        try {
            const response = await fetch(`/api/document-status/${docId}?session_id=${state.sessionId}`);
            if (!response.ok) throw new Error('Failed to get status');
            
            const data = await response.json();
            const status = data.status || 'error';
            
            const index = state.documents.findIndex(d => d.id === docId);
            if (index !== -1) {
                state.documents[index].status = status;
                renderDocuments();
                
                if (status === 'indexed') {
                    showToast(`Document ready: ${state.documents[index].name}`, 'success');
                    updateDocumentCount();
                } else if (status === 'error') {
                    const errorMsg = data.error || 'Unknown error';
                    showToast(`Error: ${errorMsg}`, 'error');
                } else {
                    // Continue polling
                    setTimeout(checkStatus, 2000);
                }
            }
        } catch (error) {
            console.error('Polling error:', error);
            setTimeout(checkStatus, 2000);
        }
    };
    
    setTimeout(checkStatus, 2000);
}

async function clearAllDocuments() {
    if (state.documents.length === 0) return;
    
    try {
        const response = await fetch(`/api/documents?session_id=${state.sessionId}`, {
            method: 'DELETE'
        });
        
        if (!response.ok) throw new Error('Failed to delete documents');
        
        state.documents = [];
        renderDocuments();
        updateDocumentCount();
        showToast('All documents cleared', 'info');
        
    } catch (error) {
        console.error('Error clearing documents:', error);
        showToast('Error clearing documents', 'error');
    }
}

// Chat Functionality
async function sendQuestion() {
    const question = els.questionInput.value.trim();
    if (!question || state.isProcessing) return;
    
    // Clear input
    els.questionInput.value = '';
    els.questionInput.style.height = 'auto';
    els.sendBtn.disabled = true;
    
    // Hide welcome message
    if (els.welcomeMessage) els.welcomeMessage.style.display = 'none';
    
    // Add user message
    addMessage('user', question);
    
    state.isProcessing = true;
    showLoading();
    
    try {
        const response = await fetch('/api/query', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                question: question,
                session_id: state.sessionId
            })
        });
        
        const data = await response.json();
        
        if (!response.ok) {
            hideLoading();
            addMessage('assistant', data.error || 'Something went wrong. Please try again.');
            showToast(data.error || 'Query failed', 'error');
            return;
        }
        
        hideLoading();
        addMessage('assistant', data.answer || "Sorry, I couldn't generate an answer.", data.sources || []);
        
    } catch (error) {
        console.error('Error sending query:', error);
        hideLoading();
        addMessage('assistant', "An error occurred while generating the response.");
        showToast('Error communicating with the server', 'error');
    } finally {
        state.isProcessing = false;
        els.sendBtn.disabled = els.questionInput.value.trim().length === 0;
    }
}

function addMessage(role, content, sources = []) {
    state.messages.push({ role, content, sources });
    
    const messageDiv = document.createElement('div');
    messageDiv.className = `message ${role}`;
    
    const bubbleDiv = document.createElement('div');
    bubbleDiv.className = 'message-bubble';
    
    if (role === 'assistant') {
        // Parse markdown for assistant messages
        const parsedContent = marked.parse(content);
        const cleanContent = DOMPurify.sanitize(parsedContent);
        bubbleDiv.innerHTML = cleanContent;
        
        if (sources && sources.length > 0) {
            const sourcesDiv = document.createElement('div');
            sourcesDiv.className = 'sources-container';
            const label = document.createElement('span');
            label.className = 'sources-label';
            label.textContent = 'Sources:';
            sourcesDiv.appendChild(label);
            sources.forEach(source => {
                const pill = document.createElement('span');
                pill.className = 'source-pill';
                // source may be a string or {document, page} object
                if (typeof source === 'string') {
                    pill.textContent = source;
                } else {
                    const page = source.page ? ` (p.${source.page})` : '';
                    pill.textContent = `${source.document}${page}`;
                }
                sourcesDiv.appendChild(pill);
            });
            bubbleDiv.appendChild(sourcesDiv);
        }
    } else {
        // Just text for user
        const p = document.createElement('p');
        p.textContent = content;
        bubbleDiv.appendChild(p);
    }
    
    messageDiv.appendChild(bubbleDiv);
    els.chatContainer.appendChild(messageDiv);
    scrollToBottom();
}

function showLoading() {
    const loadingDiv = document.createElement('div');
    loadingDiv.className = 'loading-indicator';
    loadingDiv.id = 'loadingIndicator';
    
    for (let i = 0; i < 3; i++) {
        const dot = document.createElement('div');
        dot.className = 'dot';
        loadingDiv.appendChild(dot);
    }
    
    els.chatContainer.appendChild(loadingDiv);
    scrollToBottom();
}

function hideLoading() {
    const loadingDiv = document.getElementById('loadingIndicator');
    if (loadingDiv) {
        loadingDiv.remove();
    }
}

function scrollToBottom() {
    els.chatContainer.scrollTop = els.chatContainer.scrollHeight;
}

// Rendering
function renderDocuments() {
    els.documentList.innerHTML = '';
    
    if (state.documents.length === 0) {
        els.documentList.innerHTML = '<p style="color: #94a3b8; font-size: 0.9rem; text-align: center; margin-top: 1rem;">No documents uploaded</p>';
        return;
    }
    
    state.documents.forEach(doc => {
        const docEl = document.createElement('div');
        docEl.className = 'doc-item';
        
        let statusText = 'Processing...';
        if (doc.status === 'indexed') statusText = 'Indexed';
        if (doc.status === 'error') statusText = 'Error';
        if (doc.status === 'uploading') statusText = 'Uploading...';
        
        docEl.innerHTML = `
            <div class="doc-info">
                <span class="doc-name" title="${doc.name}">${doc.name}</span>
            </div>
            <div class="doc-meta">
                <span>${formatFileSize(doc.size)}</span>
                <span class="status-badge ${doc.status}">${statusText}</span>
            </div>
        `;
        
        els.documentList.appendChild(docEl);
    });
}

function updateDocumentCount() {
    const indexedCount = state.documents.filter(d => d.status === 'indexed').length;
    els.documentCount.textContent = `${indexedCount} document${indexedCount !== 1 ? 's' : ''} indexed`;
}

// Utilities
function showToast(message, type = 'info') {
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.textContent = message;
    
    els.toastContainer.appendChild(toast);
    
    // Remove after animation completes (4s total)
    setTimeout(() => {
        toast.remove();
    }, 4000);
}

function formatFileSize(bytes) {
    if (bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
}

function generateUUID() {
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function(c) {
        const r = Math.random() * 16 | 0, v = c === 'x' ? r : (r & 0x3 | 0x8);
        return v.toString(16);
    });
}

// Start
document.addEventListener('DOMContentLoaded', init);
