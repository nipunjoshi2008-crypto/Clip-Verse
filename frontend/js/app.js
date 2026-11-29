// AutoClip Studio Frontend Single Page Application Engine
// ============================================================================
// Global API Router & Multi-Engine Auto-Bridge (Localhost NVENC & Cloud Serverless)
// ============================================================================
let API_BASE = localStorage.getItem("clipverse_api_base") || "";

function getApiUrl(path) {
  if (!path || typeof path !== "string") return path;
  if (path.startsWith("/api/") || path.startsWith("/media/") || path.startsWith("api/")) {
    const cleanPath = path.startsWith("/") ? path : `/${path}`;
    const base = localStorage.getItem("clipverse_api_base") || API_BASE || "";
    if (base) {
      return `${base.replace(/\/+$/, "")}${cleanPath}`;
    }
  }
  return path;
}

// Transparent fetch proxy ensuring all /api requests respect the selected engine
const _nativeFetch = window.fetch;
window.fetch = function(input, init) {
  if (typeof input === "string") {
    input = getApiUrl(input);
  } else if (input instanceof Request) {
    const newUrl = getApiUrl(input.url);
    if (newUrl !== input.url) {
      input = new Request(newUrl, input);
    }
  }
  return _nativeFetch(input, init);
};

// Multi-Engine Auto-Bridge & Switcher Logic
async function initEngineBridge() {
  const manual = localStorage.getItem("clipverse_manual_mode");
  const isLocalHost = window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1";

  if (manual === "cloud") {
    API_BASE = "";
    localStorage.removeItem("clipverse_api_base");
    updateEngineUI("cloud");
    return;
  }
  if (manual === "custom" && localStorage.getItem("clipverse_api_base")) {
    API_BASE = localStorage.getItem("clipverse_api_base");
    updateEngineUI("custom", API_BASE);
    return;
  }

  // When viewing from remote/Vercel (e.g. clipverse-omega.vercel.app), probe if user has local engine running
  if (!isLocalHost) {
    try {
      const probeController = new AbortController();
      const probeTimer = setTimeout(() => probeController.abort(), 1200);
      const probe = await _nativeFetch("http://127.0.0.1:8000/api/stats", {
        signal: probeController.signal,
        headers: { "Accept": "application/json" }
      });
      clearTimeout(probeTimer);
      if (probe.ok) {
        API_BASE = "http://127.0.0.1:8000";
        localStorage.setItem("clipverse_api_base", API_BASE);
        updateEngineUI("local", API_BASE);
        console.log("⚡ Auto-connected to running Local Hardware Engine at http://127.0.0.1:8000");
        return;
      }
    } catch (e) {
      // Local engine not running or blocked, use cloud
    }
  }

  API_BASE = isLocalHost ? "" : "";
  updateEngineUI(isLocalHost ? "local" : "cloud");
}

function updateEngineUI(mode, customUrl = "") {
  const statusPill = document.getElementById("ai-status-pill");
  if (!statusPill) return;

  if (mode === "local") {
    statusPill.className = "cursor-pointer flex items-center space-x-1.5 sm:space-x-2 bg-emerald-50 border border-emerald-200 text-emerald-800 px-2.5 sm:px-3 py-1 rounded-full text-xs font-semibold select-none shadow-sm hover:bg-emerald-100 transition";
    statusPill.innerHTML = `
      <span class="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span>
      <span class="text-[11px] sm:text-xs font-semibold">Local Engine (NVENC)</span>
      <i data-lucide="chevron-down" class="w-3 h-3 text-emerald-600"></i>
    `;
    statusPill.title = "Connected to Local Hardware Engine (Unlimited time, GPU NVENC) - Click to change";
  } else if (mode === "cloud") {
    statusPill.className = "cursor-pointer flex items-center space-x-1.5 sm:space-x-2 bg-neutral-100 border border-neutral-300 text-neutral-800 px-2.5 sm:px-3 py-1 rounded-full text-xs font-semibold select-none shadow-sm hover:bg-neutral-200 transition";
    statusPill.innerHTML = `
      <span class="w-2 h-2 rounded-full bg-blue-500"></span>
      <span class="text-[11px] sm:text-xs font-semibold">Cloud Serverless</span>
      <i data-lucide="chevron-down" class="w-3 h-3 text-neutral-600"></i>
    `;
    statusPill.title = "Running on Vercel Cloud Serverless Function - Click to connect Local Engine";
  } else {
    statusPill.className = "cursor-pointer flex items-center space-x-1.5 sm:space-x-2 bg-purple-50 border border-purple-200 text-purple-800 px-2.5 sm:px-3 py-1 rounded-full text-xs font-semibold select-none shadow-sm hover:bg-purple-100 transition";
    statusPill.innerHTML = `
      <span class="w-2 h-2 rounded-full bg-purple-500"></span>
      <span class="text-[11px] sm:text-xs font-semibold">Custom Engine</span>
      <i data-lucide="chevron-down" class="w-3 h-3 text-purple-600"></i>
    `;
    statusPill.title = `Connected to: ${customUrl} - Click to change`;
  }
  statusPill.onclick = () => openEngineSwitcherModal();
  if (window.lucide) lucide.createIcons();
}

function openEngineSwitcherModal() {
  const modal = document.getElementById("modal-engine-switcher");
  if (!modal) return;
  const currentBase = localStorage.getItem("clipverse_api_base") || API_BASE || "";
  const manual = localStorage.getItem("clipverse_manual_mode") || (currentBase ? "local" : "cloud");

  const rLocal = document.getElementById("engine-opt-local");
  const rCloud = document.getElementById("engine-opt-cloud");
  const rCustom = document.getElementById("engine-opt-custom");
  const customInput = document.getElementById("custom-engine-url-input");

  if (manual === "local" || currentBase.includes("127.0.0.1") || currentBase.includes("localhost")) {
    if (rLocal) rLocal.checked = true;
  } else if (manual === "custom") {
    if (rCustom) rCustom.checked = true;
    if (customInput) customInput.value = currentBase;
  } else {
    if (rCloud) rCloud.checked = true;
  }

  modal.classList.remove("hidden");
  modal.classList.add("flex");
  if (window.lucide) lucide.createIcons();
}

function closeEngineSwitcherModal() {
  const modal = document.getElementById("modal-engine-switcher");
  if (modal) {
    modal.classList.add("hidden");
    modal.classList.remove("flex");
  }
}

function selectEngineOption(opt) {
  const r = document.getElementById(`engine-opt-${opt}`);
  if (r) r.checked = true;
}

async function applyEngineSelection() {
  const rLocal = document.getElementById("engine-opt-local");
  const rCloud = document.getElementById("engine-opt-cloud");
  const rCustom = document.getElementById("engine-opt-custom");
  const customInput = document.getElementById("custom-engine-url-input");

  if (rLocal && rLocal.checked) {
    API_BASE = "http://127.0.0.1:8000";
    localStorage.setItem("clipverse_api_base", API_BASE);
    localStorage.setItem("clipverse_manual_mode", "local");
    updateEngineUI("local", API_BASE);
    showToast("Switched to Local Machine Engine (127.0.0.1:8000)", "success");
  } else if (rCustom && rCustom.checked) {
    const val = (customInput ? customInput.value.trim() : "");
    if (!val) {
      showToast("Please enter a valid backend URL", "error");
      return;
    }
    API_BASE = val;
    localStorage.setItem("clipverse_api_base", API_BASE);
    localStorage.setItem("clipverse_manual_mode", "custom");
    updateEngineUI("custom", API_BASE);
    showToast(`Switched to Custom Backend: ${API_BASE}`, "success");
  } else {
    API_BASE = "";
    localStorage.removeItem("clipverse_api_base");
    localStorage.setItem("clipverse_manual_mode", "cloud");
    updateEngineUI("cloud");
    showToast("Switched to Vercel Cloud Serverless Engine", "info");
  }
  closeEngineSwitcherModal();
  loadStats();
  loadDashboardProjects();
}

let currentProjectId = null;
let currentProject = null;
let currentClips = [];
let currentEditingClipId = null;
let sseSource = null;

// Initialize on page load
document.addEventListener("DOMContentLoaded", () => {
  initEngineBridge();
  loadStats();
  loadDashboardProjects();
  loadSettings();
  initSmoothScroll();
  initScrollVideoEngine();
  initShowcaseMotion();
  lucide.createIcons();

  // Check if URL has hash route, query param, or page context
  const urlParams = new URLSearchParams(window.location.search);
  const paramProjectId = urlParams.get("project_id");
  if (paramProjectId) {
    currentProjectId = paramProjectId;
    localStorage.setItem("clipverse_current_project_id", paramProjectId);
  } else if (!currentProjectId) {
    const stored = localStorage.getItem("clipverse_current_project_id");
    if (stored) currentProjectId = stored;
  }

  const isStudioPage = !!document.getElementById("is-studio-page") || window.location.pathname.includes("studio");
  const hash = window.location.hash.replace("#", "");
  if (hash && ["dashboard", "upload", "processing", "results", "editor", "export", "settings"].includes(hash)) {
    navigate(hash);
  } else if (isStudioPage) {
    navigate("upload");
  } else {
    navigate("dashboard");
  }
});

// View Navigation & Router
function navigate(viewName) {
  const targetView = document.getElementById(`view-${viewName}`);
  
  // If target view is not on current page, redirect seamlessly
  if (!targetView) {
    if (viewName === "dashboard") {
      window.location.href = "/";
    } else {
      window.location.href = `/studio#${viewName}`;
    }
    return;
  }

  window.location.hash = viewName;
  document.querySelectorAll(".view-panel").forEach(p => p.classList.add("hidden"));
  document.querySelectorAll(".nav-btn").forEach(b => {
    b.classList.remove("text-white", "bg-[#111111]", "shadow-sm");
    b.classList.add("text-[#707070]");
  });

  targetView.classList.remove("hidden");

  const targetNav = document.getElementById(`nav-${viewName}`);
  if (targetNav) {
    targetNav.classList.remove("text-[#707070]");
    targetNav.classList.add("text-white", "bg-[#111111]", "shadow-sm");
  }

  // Load specific data when view is opened
  if (viewName === "dashboard") {
    loadStats();
    loadDashboardProjects();
  } else if (viewName === "results" || viewName === "editor" || viewName === "export") {
    if (currentProjectId) {
      loadProjectClips(currentProjectId);
    } else {
      const stored = localStorage.getItem("clipverse_current_project_id");
      if (stored) {
        currentProjectId = stored;
        loadProjectClips(stored);
      } else {
        fetchLatestProjectAndLoadClips();
      }
    }
  } else if (viewName === "settings") {
    loadSettings();
  } else if (viewName === "upload") {
    setTimeout(() => {
      const input = document.getElementById("youtube-url-input");
      if (input) input.focus();
    }, 80);
  }

  setTimeout(() => lucide.createIcons(), 50);
}

// Toast Notifications
function showToast(message, type = "info") {
  const toast = document.getElementById("toast");
  const msg = document.getElementById("toast-message");
  const icon = document.getElementById("toast-icon");
  if (!toast || !msg) return;

  msg.innerText = message;
  toast.classList.remove("translate-y-24", "opacity-0");
  toast.classList.add("translate-y-0", "opacity-100");

  setTimeout(() => {
    toast.classList.add("translate-y-24", "opacity-0");
    toast.classList.remove("translate-y-0", "opacity-100");
  }, 3500);
}

// 1. DASHBOARD & STATS
async function loadStats() {
  const elProjects = document.getElementById("stat-total-projects");
  if (!elProjects) return;
  try {
    const res = await fetch("/api/stats");
    if (!res.ok) return;
    const data = await res.json();
    elProjects.innerText = data.total_projects || 0;
    const elClips = document.getElementById("stat-total-clips");
    if (elClips) elClips.innerText = data.total_clips || 0;
    const elJobs = document.getElementById("stat-active-jobs");
    if (elJobs) elJobs.innerText = data.active_jobs || 0;
    
    const elStorage = document.getElementById("stat-total-storage");
    if (elStorage) {
      const mb = (data.total_storage_bytes / (1024 * 1024)).toFixed(1);
      elStorage.innerText = `${mb} MB`;
    }
  } catch (e) {
    console.error("Failed to load stats", e);
  }
}

async function loadDashboardProjects() {
  const container = document.getElementById("projects-list-container");
  if (!container) return;

  try {
    const res = await fetch("/api/projects");
    if (!res.ok) return;
    const projects = await res.json();

    if (!projects || projects.length === 0) {
      container.innerHTML = `
        <div class="studio-card p-8 text-center text-gray-500 col-span-full">
          <i data-lucide="inbox" class="w-10 h-10 mx-auto mb-2 text-gray-600"></i>
          <p>No projects yet. Click "Upload Video" to start auto-clipping!</p>
        </div>
      `;
      lucide.createIcons();
      return;
    }

    container.innerHTML = projects.map(p => {
      const mins = Math.floor((p.duration || 0) / 60);
      const secs = Math.floor((p.duration || 0) % 60);
      const durStr = `${mins}m ${secs}s`;
      const sizeMb = ((p.file_size || 0) / (1024 * 1024)).toFixed(1);

      let statusBadge = `<span class="bg-[#F1F1F1] text-[#111111] border border-[#E7E7E7] px-2.5 py-0.5 rounded-full text-[10px] font-semibold">${p.status}</span>`;
      if (p.status === "completed") {
        statusBadge = `<span class="bg-emerald-500/10 text-emerald-700 border border-emerald-500/30 px-2.5 py-0.5 rounded-full text-[10px] font-semibold">Completed</span>`;
      } else if (p.status === "processing") {
        statusBadge = `<span class="bg-amber-500/10 text-amber-700 border border-amber-500/30 px-2.5 py-0.5 rounded-full text-[10px] font-semibold animate-pulse">Processing (${Math.round(p.progress_percent || 0)}%)</span>`;
      } else if (p.status === "failed") {
        statusBadge = `<span class="bg-red-500/10 text-red-700 border border-red-500/30 px-2.5 py-0.5 rounded-full text-[10px] font-semibold">Failed</span>`;
      }

      const sourceBadge = p.source_url 
        ? `<span class="bg-[#F1F1F1] text-[#111111] border border-[#E7E7E7] px-2 py-0.5 rounded-full text-[10px] font-semibold flex items-center space-x-1"><i data-lucide="youtube" class="w-3 h-3 text-red-600"></i><span>YouTube</span></span>`
        : "";

      return `
        <div class="studio-card p-5 flex flex-col justify-between hover:border-[#111111] transition bg-white border border-[#E7E7E7] rounded-2xl">
          <div class="space-y-2">
            <div class="flex items-center justify-between">
              <div class="flex items-center space-x-1.5">
                ${statusBadge}
                ${sourceBadge}
              </div>
              <span class="text-[11px] text-[#707070]">${sizeMb > 0 ? sizeMb + ' MB' : 'Web Stream'}</span>
            </div>
            <h3 class="text-base font-bold text-[#111111] line-clamp-1">${escapeHtml(p.title)}</h3>
            <div class="flex items-center space-x-3 text-xs text-[#707070]">
              <span class="flex items-center space-x-1"><i data-lucide="clock" class="w-3.5 h-3.5"></i><span>${durStr}</span></span>
              ${p.width ? `<span>${p.width}x${p.height}</span>` : ""}
            </div>
          </div>
          <div class="pt-4 mt-3 border-t border-[#E7E7E7] flex items-center justify-between">
            <button onclick="openProject('${p.id}')" class="text-xs font-semibold text-[#111111] hover:text-[#707070] flex items-center space-x-1">
              <span>Open Project</span>
              <i data-lucide="arrow-right" class="w-3.5 h-3.5"></i>
            </button>
            <button onclick="deleteProjectAction('${p.id}')" class="text-[#707070] hover:text-red-500 p-1" title="Delete">
              <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
            </button>
          </div>
        </div>
      `;
    }).join("");

    lucide.createIcons();
  } catch (e) {
    console.error("Failed to load projects", e);
  }
}

async function fetchLatestProjectAndLoadClips() {
  try {
    const res = await fetch("/api/projects");
    if (!res.ok) return;
    const projects = await res.json();
    if (projects && projects.length > 0) {
      const latest = projects[0];
      if (latest && latest.id) {
        currentProjectId = latest.id;
        localStorage.setItem("clipverse_current_project_id", latest.id);
        loadProjectClips(latest.id);
      }
    }
  } catch (e) {
    console.error("Failed to load latest project clips", e);
  }
}

async function openProject(projectId) {
  currentProjectId = projectId;
  localStorage.setItem("clipverse_current_project_id", projectId);
  try {
    const res = await fetch(`/api/projects/${projectId}`);
    if (!res.ok) return;
    const proj = await res.json();
    currentProject = proj;

    if (proj.status === "processing" || proj.status === "created") {
      navigate("processing");
      connectProjectEvents(projectId);
    } else {
      navigate("results");
    }
  } catch (e) {
    console.error("Error opening project", e);
  }
}

async function deleteProjectAction(projectId) {
  if (!confirm("Are you sure you want to delete this project and its clips?")) return;
  try {
    const res = await fetch(`/api/projects/${projectId}`, { method: "DELETE" });
    if (res.ok) {
      showToast("Project deleted successfully");
      loadStats();
      loadDashboardProjects();
    }
  } catch (e) {
    showToast("Error deleting project", "error");
  }
}

// 2. PASTE LINK & STREAM INGESTION ENGINE
let lastInspectedYouTubeInfo = null;
let selectedDocumentFile = null;
let selectedVideoFile = null;
let selectedTargetClipsCount = 1;

function setTargetClipsCount(count) {
  count = parseInt(count) || 1;
  selectedTargetClipsCount = count;

  const hiddenInput = document.getElementById("selected-target-clips");
  if (hiddenInput) hiddenInput.value = count;

  const ytSelect = document.getElementById("yt-clips-count");
  if (ytSelect && parseInt(ytSelect.value) !== count) {
    ytSelect.value = count.toString();
  }

  [1, 2, 3, 5, 10].forEach(n => {
    const pill = document.getElementById(`pill-count-${n}`);
    if (pill) {
      if (n === count) {
        pill.className = "count-pill py-2.5 px-2 rounded-xl border border-[#111111] bg-[#111111] text-white font-bold text-xs flex flex-col items-center justify-center transition shadow-sm hover:scale-[1.02]";
      } else {
        pill.className = "count-pill py-2.5 px-2 rounded-xl border border-[#E7E7E7] bg-white hover:bg-[#F8F8F8] text-[#111111] font-semibold text-xs flex flex-col items-center justify-center transition hover:scale-[1.02]";
      }
    }
  });

  const hintEl = document.getElementById("clips-count-hint");
  const videoLabelEl = document.getElementById("video-upload-clips-count-label");
  const btnQuickEl = document.getElementById("btn-quick-generate-text");
  const btnUploadEl = document.getElementById("btn-upload-video-text");
  const btnSubmitUrlEl = document.getElementById("btn-submit-url");

  let hintText = "1 Clip (Fastest • Single Top Highlight)";
  let btnText = "Cut 1 Best Moment Clip";
  let uploadText = "Upload & Cut 1 Best Moment Clip";

  if (count === 2) {
    hintText = "2 Clips (Top 2 Viral Moments)";
    btnText = "Cut 2 Best Clips";
    uploadText = "Upload & Cut 2 Best Clips";
  } else if (count === 3) {
    hintText = "3 Clips (Tri-Pack Selection)";
    btnText = "Cut 3 Best Clips";
    uploadText = "Upload & Cut 3 Best Clips";
  } else if (count === 5) {
    hintText = "5 Clips (Key Highlights Pack)";
    btnText = "Cut 5 Best Clips";
    uploadText = "Upload & Cut 5 Best Clips";
  } else if (count === 10) {
    hintText = "10 Clips (Full Viral Collection)";
    btnText = "Cut 10 Best Clips";
    uploadText = "Upload & Cut 10 Best Clips";
  }

  if (hintEl) hintEl.innerText = hintText;
  if (videoLabelEl) videoLabelEl.innerText = `${count} Clip${count > 1 ? 's' : ''} (Selected above)`;
  if (btnQuickEl) btnQuickEl.innerText = btnText;
  if (btnUploadEl) btnUploadEl.innerText = uploadText;
  if (btnSubmitUrlEl) {
    btnSubmitUrlEl.innerHTML = `
      <i data-lucide="scissors" class="w-4 h-4"></i>
      <span>Analyze & Cut ${count} Best Clip${count > 1 ? 's' : ''}</span>
    `;
    lucide.createIcons();
  }
}

// Document Attachment Handlers
async function handleDocumentSelected(event) {
  const file = event.target.files && event.target.files[0];
  if (!file) return;
  selectedDocumentFile = file;

  const badge = document.getElementById("attached-doc-badge");
  const nameEl = document.getElementById("attached-doc-name");
  const wordsEl = document.getElementById("attached-doc-words");
  const labelEl = document.getElementById("btn-doc-label");

  if (nameEl) nameEl.innerText = file.name;
  if (wordsEl) wordsEl.innerText = "Analyzing...";
  if (badge) badge.classList.remove("hidden");
  if (labelEl) labelEl.innerText = "Change Document";

  try {
    const formData = new FormData();
    formData.append("document_file", file);
    const res = await fetch("/api/projects/inspect-document", {
      method: "POST",
      body: formData
    });
    if (res.ok) {
      const data = await res.json();
      if (wordsEl) wordsEl.innerText = `${data.word_count || 0} words parsed`;
      showToast(`Document attached: ${file.name} (${data.word_count} words)`, "success");
    } else {
      if (wordsEl) wordsEl.innerText = `${(file.size / 1024).toFixed(1)} KB`;
    }
  } catch (e) {
    if (wordsEl) wordsEl.innerText = `${(file.size / 1024).toFixed(1)} KB`;
  }
  lucide.createIcons();
}

function removeAttachedDocument() {
  selectedDocumentFile = null;
  const input = document.getElementById("doc-file-input");
  if (input) input.value = "";
  const badge = document.getElementById("attached-doc-badge");
  if (badge) badge.classList.add("hidden");
  const labelEl = document.getElementById("btn-doc-label");
  if (labelEl) labelEl.innerText = "Attach Document";
  showToast("Document detached", "info");
}

// Local Video File Upload Handlers (Under Link Box)
function handleVideoFileSelected(event) {
  const file = event.target.files && event.target.files[0];
  if (!file) return;
  setVideoFile(file);
}

function handleVideoDragOver(event) {
  event.preventDefault();
  event.stopPropagation();
  const dz = document.getElementById("video-dropzone");
  if (dz) {
    dz.classList.add("border-[#111111]", "bg-[#F1F1F1]");
  }
}

function handleVideoDragLeave(event) {
  event.preventDefault();
  event.stopPropagation();
  const dz = document.getElementById("video-dropzone");
  if (dz) {
    dz.classList.remove("border-[#111111]", "bg-[#F1F1F1]");
  }
}

function handleVideoDrop(event) {
  event.preventDefault();
  event.stopPropagation();
  const dz = document.getElementById("video-dropzone");
  if (dz) {
    dz.classList.remove("border-[#111111]", "bg-[#F1F1F1]");
  }

  const files = event.dataTransfer && event.dataTransfer.files;
  if (files && files.length > 0) {
    setVideoFile(files[0]);
  }
}

function setVideoFile(file) {
  selectedVideoFile = file;
  const card = document.getElementById("video-selected-card");
  const nameEl = document.getElementById("video-selected-name");
  const metaEl = document.getElementById("video-selected-meta");

  if (nameEl) nameEl.innerText = file.name;
  if (metaEl) {
    const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
    metaEl.innerText = `${sizeMb} MB • Video File`;
  }
  if (card) card.classList.remove("hidden");
  showToast(`Video selected: ${file.name}`, "info");
  lucide.createIcons();
}

function clearSelectedVideoFile() {
  selectedVideoFile = null;
  const input = document.getElementById("video-file-input");
  if (input) input.value = "";
  const card = document.getElementById("video-selected-card");
  if (card) card.classList.add("hidden");
  showToast("Video selection cleared", "info");
}

async function submitVideoFileUpload() {
  if (!selectedVideoFile) {
    showToast("Please choose or drag a video file first", "error");
    const input = document.getElementById("video-file-input");
    if (input) input.click();
    return;
  }

  const btn = document.getElementById("btn-upload-video-submit");
  const origHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i><span>Uploading Video & Starting AI...</span>`;
    lucide.createIcons();
  }

  try {
    const formData = new FormData();
    formData.append("file", selectedVideoFile);
    if (selectedDocumentFile) {
      formData.append("document_file", selectedDocumentFile);
    }
    const layoutStrategy = document.getElementById("selected-layout-strategy")?.value || "auto";
    formData.append("title", selectedVideoFile.name.replace(/\.[^/.]+$/, ""));
    formData.append("auto_start", "true");
    formData.append("target_clips", selectedTargetClipsCount);
    formData.append("layout", layoutStrategy);

    const res = await fetch("/api/projects", {
      method: "POST",
      body: formData
    });

    let data;
    try {
      data = await res.json();
    } catch (e) {
      const errText = await res.text().catch(() => "");
      throw new Error(errText || `Server error (${res.status})`);
    }
    if (!res.ok) {
      throw new Error(data.detail || "Failed to upload video");
    }

    currentProjectId = data.project_id;
    showToast("Video uploaded! Analyzing complete timeline to cut best moment...", "success");

    clearSelectedVideoFile();
    removeAttachedDocument();

    navigate("processing");
    connectProjectEvents(currentProjectId);
  } catch (err) {
    console.error("Video upload error:", err);
    showToast(`Upload failed: ${err.message}`, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml;
      lucide.createIcons();
    }
  }
}

function selectPreset(btn, preset) {
  document.querySelectorAll(".preset-btn").forEach(b => {
    b.classList.remove("border-[#111111]", "bg-[#111111]", "text-white");
    b.classList.add("border-white/10", "bg-[#0a0f1d]", "text-gray-400");
  });
  btn.classList.add("border-[#111111]", "bg-[#111111]", "text-white");
  btn.classList.remove("border-white/10", "bg-[#0a0f1d]", "text-gray-400");
}

function selectLayoutStrategy(strategy) {
  const hiddenInput = document.getElementById("selected-layout-strategy");
  if (hiddenInput) hiddenInput.value = strategy;

  const strategies = ["auto", "split_screen_gaming", "blur_background", "speaker_tracking"];
  strategies.forEach(s => {
    const pill = document.getElementById(`layout-pill-${s}`);
    if (!pill) return;
    if (s === strategy) {
      pill.className = "layout-pill py-2 px-2.5 rounded-xl border border-[#111111] bg-[#111111] text-white font-bold text-xs flex items-center justify-center space-x-1.5 transition hover:scale-[1.02] shadow-sm";
    } else {
      pill.className = "layout-pill py-2 px-2.5 rounded-xl border border-white/10 bg-[#0a0f1d] hover:bg-white/5 text-gray-400 font-semibold text-xs flex items-center justify-center space-x-1.5 transition hover:scale-[1.02]";
    }
  });

  const names = {
    auto: "Auto Smart Detect",
    split_screen_gaming: "50/50 Gaming Split (Facecam + Gameplay)",
    blur_background: "Bokeh Blurred Background",
    speaker_tracking: "Speaker Active Crop"
  };
  showToast(`Layout selected: ${names[strategy] || strategy}`, "info");
}

async function pasteClipboardUrl() {
  const input = document.getElementById("youtube-url-input");
  if (!input) return;

  try {
    if (navigator.clipboard && navigator.clipboard.readText) {
      const text = await navigator.clipboard.readText();
      if (text && text.trim()) {
        input.value = text.trim();
        showToast("URL pasted from clipboard!", "info");
        fetchAndAnalyzeLink();
        return;
      }
    }
  } catch (err) {
    console.warn("Clipboard read not permitted or failed", err);
  }
  input.focus();
  input.select();
  showToast("Please paste your link into the box (Ctrl+V)", "info");
}

function clearLinkInput() {
  const input = document.getElementById("youtube-url-input");
  if (input) input.value = "";
  const previewCard = document.getElementById("youtube-preview-card");
  if (previewCard) previewCard.classList.add("hidden");
  lastInspectedYouTubeInfo = null;
  showToast("Link cleared", "info");
}

function loadExampleUrl(url) {
  const input = document.getElementById("youtube-url-input");
  if (input) {
    input.value = url;
    fetchAndAnalyzeLink();
  }
}

function onLinkInputChanged() {
  const input = document.getElementById("youtube-url-input");
  if (!input) return;
  const val = input.value.trim();
  if (!val) {
    const previewCard = document.getElementById("youtube-preview-card");
    if (previewCard) previewCard.classList.add("hidden");
    lastInspectedYouTubeInfo = null;
  }
}

async function fetchAndAnalyzeLink() {
  const input = document.getElementById("youtube-url-input");
  const btn = document.getElementById("btn-inspect-url");
  const previewCard = document.getElementById("youtube-preview-card");
  if (!input) return;

  const url = input.value.trim();
  if (!url) {
    showToast("Please paste a video or live stream link", "error");
    input.focus();
    return;
  }

  const originalBtnHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i data-lucide="loader-2" class="w-3.5 h-3.5 animate-spin text-[#111111]"></i><span>Fetching...</span>`;
    lucide.createIcons();
  }

  try {
    const res = await fetch("/api/projects/inspect-url", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url })
    });

    let data;
    try {
      data = await res.json();
    } catch (e) {
      const errText = await res.text().catch(() => "");
      throw new Error(errText || `Server error (${res.status})`);
    }
    if (!res.ok) {
      throw new Error(data.detail || "Unable to load video link");
    }

    const info = data.info || {};
    lastInspectedYouTubeInfo = info;

    const thumbImg = document.getElementById("yt-preview-thumb");
    const titleEl = document.getElementById("yt-preview-title");
    const uploaderEl = document.getElementById("yt-preview-uploader");
    const descEl = document.getElementById("yt-preview-desc");
    const durEl = document.getElementById("yt-preview-duration");
    const liveTag = document.getElementById("yt-live-tag");
    const customTitleInput = document.getElementById("yt-custom-title");

    if (thumbImg) thumbImg.src = info.thumbnail || "";
    if (titleEl) titleEl.innerText = info.title || "YouTube Video";
    if (uploaderEl) uploaderEl.innerText = info.uploader || "YouTube Channel";
    if (descEl) descEl.innerText = info.description || "No description provided.";
    if (customTitleInput) customTitleInput.placeholder = info.title || "Leave empty to use original title";

    if (durEl) {
      const dur = info.duration || 0;
      if (dur > 0) {
        const hrs = Math.floor(dur / 3600);
        const mins = Math.floor((dur % 3600) / 60);
        const secs = Math.floor(dur % 60);
        durEl.innerText = hrs > 0 
          ? `${hrs}:${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`
          : `${mins}:${secs.toString().padStart(2, '0')}`;
        durEl.classList.remove("hidden");
      } else {
        durEl.innerText = info.is_live ? "LIVE" : "Stream";
      }
    }

    if (liveTag) {
      if (info.is_live) {
        liveTag.classList.remove("hidden");
      } else {
        liveTag.classList.add("hidden");
      }
    }

    if (previewCard) {
      previewCard.classList.remove("hidden");
      previewCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
    showToast("Link fetched successfully! Configure and generate.", "success");
  } catch (err) {
    console.error("Failed to inspect URL:", err);
    showToast(`Failed: ${err.message}`, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = originalBtnHtml;
    }
    lucide.createIcons();
  }
}

// Backward compatibility alias
const inspectYouTubeUrl = fetchAndAnalyzeLink;

async function fetchAndDirectGenerateClips() {
  const input = document.getElementById("youtube-url-input");
  if (!input) return;
  const url = input.value.trim();
  if (!url) {
    showToast("Please paste a video or stream link first", "error");
    input.focus();
    return;
  }

  // If already inspected, proceed directly
  if (lastInspectedYouTubeInfo && lastInspectedYouTubeInfo.url === url) {
    submitYouTubeProject();
    return;
  }

  const quickBtn = document.getElementById("btn-quick-generate");
  const origHtml = quickBtn ? quickBtn.innerHTML : "";
  if (quickBtn) {
    quickBtn.disabled = true;
    quickBtn.innerHTML = `<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i><span>Analyzing Link...</span>`;
    lucide.createIcons();
  }

  try {
    const res = await fetch("/api/projects/inspect-url", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url })
    });

    let data;
    try {
      data = await res.json();
    } catch (e) {
      const errText = await res.text().catch(() => "");
      throw new Error(errText || `Server error (${res.status})`);
    }
    if (!res.ok) {
      throw new Error(data.detail || "Unable to inspect video link");
    }

    lastInspectedYouTubeInfo = data.info || {};
    submitYouTubeProject();
  } catch (err) {
    showToast(`Error: ${err.message}`, "error");
    if (quickBtn) {
      quickBtn.disabled = false;
      quickBtn.innerHTML = origHtml;
      lucide.createIcons();
    }
  }
}

async function submitYouTubeProject() {
  const input = document.getElementById("youtube-url-input");
  const customTitleInput = document.getElementById("yt-custom-title");
  const aspectSelect = document.getElementById("yt-aspect-ratio");
  const submitBtn = document.getElementById("btn-submit-url");

  if (!input) return;
  const url = input.value.trim();
  if (!url) {
    showToast("Please enter a valid link", "error");
    return;
  }

  const customTitle = customTitleInput ? customTitleInput.value.trim() : "";
  const aspectRatio = aspectSelect ? aspectSelect.value : "9:16";
  const layoutStrategy = document.getElementById("selected-layout-strategy")?.value || "auto";

  if (submitBtn) {
    submitBtn.disabled = true;
    submitBtn.innerHTML = `<i data-lucide="loader-2" class="w-4 h-4 animate-spin"></i><span>Connecting to Stream...</span>`;
    lucide.createIcons();
  }

  try {
    let res;
    if (selectedDocumentFile) {
      const formData = new FormData();
      formData.append("url", url);
      formData.append("document_file", selectedDocumentFile);
      const titleVal = customTitle || (lastInspectedYouTubeInfo ? lastInspectedYouTubeInfo.title : "");
      if (titleVal) formData.append("title", titleVal);
      formData.append("aspect_ratio", aspectRatio);
      formData.append("auto_start", "true");
      formData.append("target_clips", selectedTargetClipsCount);
      formData.append("layout", layoutStrategy);

      res = await fetch("/api/projects/from-url", {
        method: "POST",
        body: formData
      });
    } else {
      res = await fetch("/api/projects/from-url", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: url,
          title: customTitle || (lastInspectedYouTubeInfo ? lastInspectedYouTubeInfo.title : null),
          target_clips: selectedTargetClipsCount,
          aspect_ratio: aspectRatio,
          layout: layoutStrategy,
          auto_start: true
        })
      });
    }

    let data;
    try {
      data = await res.json();
    } catch (e) {
      const errText = await res.text().catch(() => "");
      throw new Error(errText || `Server error (${res.status})`);
    }
    if (!res.ok) {
      throw new Error(data.detail || "Failed to start project from link");
    }

    currentProjectId = data.project_id;
    showToast("Stream link queued! Starting analysis to cut best moment...", "success");

    input.value = "";
    if (customTitleInput) customTitleInput.value = "";
    const previewCard = document.getElementById("youtube-preview-card");
    if (previewCard) previewCard.classList.add("hidden");
    lastInspectedYouTubeInfo = null;
    removeAttachedDocument();

    navigate("processing");
    connectProjectEvents(currentProjectId);

  } catch (err) {
    console.error("Failed to submit project from link:", err);
    showToast(`Failed: ${err.message}`, "error");
  } finally {
    if (submitBtn) {
      submitBtn.disabled = false;
      submitBtn.innerHTML = `
        <i data-lucide="scissors" class="w-4 h-4"></i>
        <span>Analyze & Cut Best Moment Clip</span>
      `;
      lucide.createIcons();
    }
  }
}

// Global set to track streamed clips in live feed
let streamedClipsSet = new Set();

// 3. PROCESSING PIPELINE & SSE STREAM
function connectProjectEvents(projectId) {
  if (sseSource) {
    sseSource.close();
  }

  streamedClipsSet.clear();

  const pTitle = document.getElementById("processing-project-title");
  const pMeta = document.getElementById("processing-project-meta");
  const pMsg = document.getElementById("pipeline-current-message");
  const pPct = document.getElementById("pipeline-overall-percent");
  const pBar = document.getElementById("pipeline-progress-bar-fill");
  const terminal = document.getElementById("processing-terminal");
  const viewResBtn = document.getElementById("view-results-btn");
  const cancelBtn = document.getElementById("cancel-job-btn");

  viewResBtn.classList.add("hidden");
  cancelBtn.classList.remove("hidden");

  // Reset telemetry metrics
  const targetMetric = document.getElementById("metric-target-clips");
  if (targetMetric) targetMetric.innerText = `${selectedTargetClipsCount || 1} Clip(s)`;
  const momentsMetric = document.getElementById("metric-moments-scored");
  if (momentsMetric) momentsMetric.innerText = "Evaluating signals...";
  const readyMetric = document.getElementById("metric-ready-clips");
  if (readyMetric) readyMetric.innerText = `0 / ${selectedTargetClipsCount || 1}`;
  const counterPill = document.getElementById("live-clip-counter-pill");
  if (counterPill) counterPill.innerText = "Waiting for first clip...";

  // Reset streaming container
  const liveContainer = document.getElementById("live-streaming-clips-container");
  if (liveContainer) {
    liveContainer.innerHTML = `
      <div id="live-clip-empty-placeholder" class="col-span-full py-8 text-center text-gray-500 space-y-2">
        <i data-lucide="loader" class="w-6 h-6 mx-auto animate-spin text-[#111111]"></i>
        <p class="text-xs">Analyzing timeline signals... First clip will appear right here momentarily.</p>
      </div>
    `;
    lucide.createIcons();
  }

  // Reset parallel task matrix cards
  updateParallelWorkerCard("ingest", "running");
  updateParallelWorkerCard("audio", "pending");
  updateParallelWorkerCard("visual", "pending");
  updateParallelWorkerCard("render", "pending");

  // Clear any existing polling interval
  if (window._projectPollInterval) {
    clearInterval(window._projectPollInterval);
    window._projectPollInterval = null;
  }

  // Load project metadata and sync current DB state immediately
  fetch(`/api/projects/${projectId}`)
    .then(r => r.json())
    .then(proj => {
      if (!proj) return;
      if (proj.title && pTitle) pTitle.innerText = proj.title;
      if (pMeta) {
        if (proj.source_url) {
          pMeta.innerText = `Source Stream: ${proj.source_url}`;
        } else {
          const mb = ((proj.file_size || 0) / (1024 * 1024)).toFixed(1);
          pMeta.innerText = `Source File: ${proj.original_filename || 'video.mp4'} (${mb} MB)`;
        }
      }

      // Sync stage message & progress percentage directly from DB
      if (proj.stage_message && pMsg) pMsg.innerText = proj.stage_message;
      if (typeof proj.progress_percent === "number") {
        pPct.innerText = `${Math.round(proj.progress_percent)}%`;
        pBar.style.width = `${proj.progress_percent}%`;
      }

      // If clips are already present in DB, render them immediately!
      if (proj.clips && proj.clips.length > 0) {
        proj.clips.forEach(c => {
          if (c.status === "ready") {
            appendLiveStreamedClip({
              id: c.id,
              index: c.clip_index,
              title: c.title,
              category: c.category || "Highlight",
              score: c.engagement_score || 95,
              duration: c.duration,
              video_url: `/api/clips/${c.id}/stream`,
              download_url: `/api/clips/${c.id}/download`
            }, proj.clips.length, proj.target_clips || 1);
          }
        });
      }

      if (proj.status === "completed") {
        updateParallelWorkerCard("ingest", "done");
        updateParallelWorkerCard("audio", "done");
        updateParallelWorkerCard("visual", "done");
        updateParallelWorkerCard("render", "done");
        viewResBtn.classList.remove("hidden");
        cancelBtn.classList.add("hidden");
        loadProjectClips(projectId);
      }
    })
    .catch(() => {});

  // Background polling backup every 2.5 seconds to guarantee UI updates even if SSE drops
  window._projectPollInterval = setInterval(async () => {
    try {
      const res = await fetch(`/api/projects/${projectId}`);
      if (!res.ok) return;
      const p = await res.json();
      if (!p) return;

      if (p.stage_message && pMsg) pMsg.innerText = p.stage_message;
      if (typeof p.progress_percent === "number" && pPct && pBar) {
        pPct.innerText = `${Math.round(p.progress_percent)}%`;
        pBar.style.width = `${p.progress_percent}%`;
      }

      // Replay clips
      if (p.clips && p.clips.length > 0) {
        p.clips.forEach(c => {
          if (c.status === "ready") {
            appendLiveStreamedClip({
              id: c.id,
              index: c.clip_index,
              title: c.title,
              category: c.category || "Highlight",
              score: c.engagement_score || 95,
              duration: c.duration,
              video_url: `/api/clips/${c.id}/stream`,
              download_url: `/api/clips/${c.id}/download`
            }, p.clips.length, p.target_clips || 1);
          }
        });
      }

      if (p.status === "completed") {
        clearInterval(window._projectPollInterval);
        window._projectPollInterval = null;
        updateParallelWorkerCard("ingest", "done");
        updateParallelWorkerCard("audio", "done");
        updateParallelWorkerCard("visual", "done");
        updateParallelWorkerCard("render", "done");
        viewResBtn.classList.remove("hidden");
        cancelBtn.classList.add("hidden");
        if (sseSource) sseSource.close();
        loadProjectClips(projectId);
      } else if (p.status === "failed" || p.status === "cancelled") {
        clearInterval(window._projectPollInterval);
        window._projectPollInterval = null;
        cancelBtn.classList.add("hidden");
        if (sseSource) sseSource.close();
      }
    } catch (e) {
      // Ignore polling errors
    }
  }, 2500);

  sseSource = new EventSource(getApiUrl(`/api/projects/${projectId}/events`));

  sseSource.onmessage = (e) => {
    try {
      const event = JSON.parse(e.data);
      
      // Update message & percentage
      if (event.message) pMsg.innerText = event.message;
      if (typeof event.percent === "number") {
        pPct.innerText = `${Math.round(event.percent)}%`;
        pBar.style.width = `${event.percent}%`;
      }

      // Update terminal log
      if (event.message && terminal) {
        const time = new Date().toLocaleTimeString();
        const line = document.createElement("div");
        line.innerHTML = `<span class="text-gray-500">[${time}]</span> <span class="text-[#111111] font-semibold">[${event.stage || 'STAGE'}]</span> ${escapeHtml(event.message)}`;
        terminal.appendChild(line);
        terminal.scrollTop = terminal.scrollHeight;
      }

      // Update parallel workers
      if (event.active_tasks) {
        if (event.active_tasks.ingest) updateParallelWorkerCard("ingest", event.active_tasks.ingest);
        if (event.active_tasks.audio) updateParallelWorkerCard("audio", event.active_tasks.audio);
        if (event.active_tasks.visual) updateParallelWorkerCard("visual", event.active_tasks.visual);
        if (event.active_tasks.render) updateParallelWorkerCard("render", event.active_tasks.render);
      }

      // Live stream clip ready
      if (event.clip || event.clip_ready) {
        appendLiveStreamedClip(
          event.clip || event.clip_ready, 
          event.ready_count || event.rendered_count, 
          event.total_count || event.total_clips
        );
      }

      // Parse candidate moments evaluated
      if (event.message) {
        const match = event.message.match(/Scored (\d+) candidate/i);
        if (match && document.getElementById("metric-moments-scored")) {
          document.getElementById("metric-moments-scored").innerText = `${match[1]} Moments Evaluated`;
        }
        if (event.message.includes("NVENC") && document.getElementById("metric-hw-accel")) {
          document.getElementById("metric-hw-accel").innerHTML = `<span class="w-1.5 h-1.5 rounded-full bg-emerald-400"></span><span>NVIDIA NVENC (Fast)</span>`;
        }
      }

      // Update pipeline stage stepper (fallback)
      updatePipelineStagesUI(event.stage, event.status);

      // Check completion
      if (event.status === "completed") {
        updateParallelWorkerCard("ingest", "done");
        updateParallelWorkerCard("audio", "done");
        updateParallelWorkerCard("visual", "done");
        updateParallelWorkerCard("render", "done");

        viewResBtn.classList.remove("hidden");
        cancelBtn.classList.add("hidden");
        sseSource.close();
        showToast("Processing completed! All requested clips are ready.", "success");
        loadProjectClips(projectId);
      } else if (event.status === "failed" || event.status === "cancelled") {
        sseSource.close();
        cancelBtn.classList.add("hidden");
        showToast(`Processing ${event.status}`, "error");
      }
    } catch (err) {
      console.error("SSE parse error", err);
    }
  };

  sseSource.onerror = (err) => {
    console.warn("SSE stream disconnected or ended");
  };
}

function updateParallelWorkerCard(name, state) {
  const card = document.getElementById(`task-card-${name}`);
  const badge = document.getElementById(`task-badge-${name}`);
  if (!card || !badge) return;

  const normalized = (state || "pending").toLowerCase();
  if (normalized === "running" || normalized === "active") {
    card.className = "p-3.5 rounded-xl border border-[#111111] bg-[#F8F8F8] flex flex-col justify-between space-y-2 transition shadow-sm";
    badge.className = "px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-[#111111] text-white animate-pulse";
    badge.innerText = "Running";
  } else if (normalized === "done" || normalized === "completed") {
    card.className = "p-3.5 rounded-xl border border-emerald-500/30 bg-emerald-500/5 flex flex-col justify-between space-y-2 transition";
    badge.className = "px-2 py-0.5 rounded-md text-[10px] font-bold bg-emerald-500/20 text-emerald-300";
    badge.innerText = "Done ✓";
  } else if (normalized === "failed") {
    card.className = "p-3.5 rounded-xl border border-red-500/30 bg-red-500/5 flex flex-col justify-between space-y-2 transition";
    badge.className = "px-2 py-0.5 rounded-md text-[10px] font-bold bg-red-500/20 text-red-300";
    badge.innerText = "Failed";
  } else {
    // pending
    card.className = "p-3.5 rounded-xl border border-white/5 bg-[#090e1c] flex flex-col justify-between space-y-2 transition opacity-60";
    badge.className = "px-2 py-0.5 rounded-md text-[10px] font-bold bg-white/5 text-gray-400";
    badge.innerText = "Pending";
  }
}

function appendLiveStreamedClip(clip, readyCount, totalCount) {
  if (!clip || !clip.id) return;
  if (streamedClipsSet.has(clip.id)) return;
  streamedClipsSet.add(clip.id);

  const container = document.getElementById("live-streaming-clips-container");
  if (!container) return;

  const placeholder = document.getElementById("live-clip-empty-placeholder");
  if (placeholder) placeholder.remove();

  const count = readyCount || streamedClipsSet.size;
  const total = totalCount || selectedTargetClipsCount || 1;

  const counterPill = document.getElementById("live-clip-counter-pill");
  if (counterPill) {
    counterPill.innerText = `${count} of ${total} Ready`;
  }
  const readyMetric = document.getElementById("metric-ready-clips");
  if (readyMetric) {
    readyMetric.innerText = `${count} / ${total}`;
  }

  const category = clip.category || "Highlight";
  const durationStr = clip.duration ? `${Math.round(clip.duration)}s` : "Short";
  const score = clip.score ? Math.round(clip.score) : 95;

  const card = document.createElement("div");
  card.className = "studio-card overflow-hidden bg-white border border-[#E7E7E7] hover:border-[#111111] transition shadow-md rounded-2xl flex flex-col justify-between";
  card.id = `live-clip-card-${clip.id}`;

  card.innerHTML = `
    <div class="relative bg-black aspect-[9/16] max-h-[380px] w-full flex items-center justify-center overflow-hidden rounded-t-xl group">
      <video controls preload="metadata" playsinline class="w-full h-full object-contain">
        <source src="${clip.video_url || `/api/clips/${clip.id}/stream`}" type="video/mp4">
        Your browser does not support the video tag.
      </video>
      <div class="absolute top-2 left-2 z-10">
        <span class="text-[10px] font-extrabold px-2 py-0.5 rounded-md bg-emerald-500 text-black shadow">
          ${escapeHtml(category)}
        </span>
      </div>
      <div class="absolute top-2 right-2 z-10 flex items-center space-x-1">
        <span class="text-[10px] font-bold px-2 py-0.5 rounded-md bg-black/70 backdrop-blur text-amber-300 border border-amber-500/30 flex items-center space-x-1">
          <i data-lucide="zap" class="w-3 h-3 text-amber-400"></i>
          <span>${score}/100</span>
        </span>
      </div>
    </div>
    <div class="p-3.5 space-y-2">
      <div class="flex items-center justify-between text-[11px] text-gray-400">
        <span class="font-mono text-[#111111]">#${clip.index || streamedClipsSet.size} • ${durationStr}</span>
        <span class="text-emerald-400 font-semibold flex items-center space-x-1">
          <span class="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse"></span>
          <span>Ready to Watch</span>
        </span>
      </div>
      <h4 class="text-xs font-bold text-[#111111] line-clamp-1 leading-snug" title="${escapeHtml(clip.title || 'Viral Short')}">
        ${escapeHtml(clip.title || 'AI Auto-Clipped Highlight')}
      </h4>
      <div class="flex items-center space-x-2 pt-1">
        <a href="${clip.download_url || `/api/clips/${clip.id}/download`}" download class="flex-1 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-xs flex items-center justify-center space-x-1 shadow transition">
          <i data-lucide="download" class="w-3.5 h-3.5"></i>
          <span>Download</span>
        </a>
        <button onclick="openClipInEditor('${clip.id}')" class="px-2.5 py-1.5 rounded-lg bg-[#F1F1F1] hover:bg-[#EAEAEA] border border-[#E7E7E7] text-[#111111] text-xs font-semibold transition" title="Open in Studio Editor">
          <i data-lucide="sliders" class="w-3.5 h-3.5"></i>
        </button>
      </div>
    </div>
  `;

  container.prepend(card);
  lucide.createIcons();
  showToast(`⚡ Clip #${clip.index || streamedClipsSet.size} is ready for download!`, "success");
}

function updatePipelineStagesUI(currentStage, status) {
  const stages = [
    "uploading", "extracting_audio", "transcribing", 
    "analyzing_scenes", "finding_highlights", 
    "rendering_clips", "completed"
  ];

  let effectiveStage = currentStage;
  if (currentStage === "downloading") {
    effectiveStage = "uploading";
  }

  const currIdx = stages.indexOf(effectiveStage);

  stages.forEach((stageName, idx) => {
    const el = document.getElementById(`step-${stageName}`);
    if (!el) return;
    const icon = el.querySelector(".stage-icon");
    const statusText = el.querySelector(".stage-status");

    // Dynamic title for stage 1 if downloading
    if (stageName === "uploading") {
      const titleDiv = el.querySelector(".text-\\[11px\\]");
      if (titleDiv) {
        titleDiv.innerText = (currentStage === "downloading") ? "Downloading" : "Stream / Link";
      }
    }

    if (idx < currIdx || status === "completed") {
      // Completed stage
      el.className = "stage-step p-3 rounded-xl border border-emerald-500/30 bg-emerald-500/5 text-center space-y-1";
      icon.className = "stage-icon w-8 h-8 mx-auto rounded-lg bg-emerald-500/20 text-emerald-400 flex items-center justify-center text-xs font-bold";
      icon.innerHTML = `<i data-lucide="check" class="w-4 h-4"></i>`;
      statusText.innerText = "Done";
      statusText.className = "text-[9px] text-emerald-400 stage-status";
    } else if (idx === currIdx) {
      // Active stage
      el.className = "stage-step p-3 rounded-xl border border-[#111111] bg-[#F8F8F8] text-center space-y-1 stage-active-pulse";
      icon.className = "stage-icon w-8 h-8 mx-auto rounded-lg bg-[#111111] text-white flex items-center justify-center text-xs font-bold animate-pulse";
      icon.innerText = idx + 1;
      statusText.innerText = (currentStage === "downloading") ? "Downloading" : "Active";
      statusText.className = "text-[9px] text-[#111111] font-bold stage-status";
    } else {
      // Pending stage
      el.className = "stage-step p-3 rounded-xl border border-white/5 bg-[#090e1c] text-center space-y-1 opacity-50";
      icon.className = "stage-icon w-8 h-8 mx-auto rounded-lg bg-gray-800 text-gray-400 flex items-center justify-center text-xs font-bold";
      icon.innerText = idx + 1;
      statusText.innerText = "Pending";
      statusText.className = "text-[9px] text-gray-500 stage-status";
    }
  });

  lucide.createIcons();
}

async function cancelCurrentJob() {
  if (!currentProjectId) return;
  if (!confirm("Are you sure you want to cancel processing?")) return;
  try {
    await fetch(`/api/projects/${currentProjectId}/cancel`, { method: "POST" });
    showToast("Processing job cancellation requested");
  } catch (e) {
    showToast("Error cancelling job", "error");
  }
}

function clearTerminalLogs() {
  const terminal = document.getElementById("processing-terminal");
  if (terminal) terminal.innerHTML = "";
}

// 4. RESULTS & CLIPS GALLERY
async function loadProjectClips(projectId) {
  currentProjectId = projectId;
  const gallery = document.getElementById("clips-gallery-grid");
  const exportList = document.getElementById("export-clips-list");
  if (!gallery) return;

  try {
    const res = await fetch(`/api/projects/${projectId}/clips`);
    if (!res.ok) return;
    const clips = await res.json();
    currentClips = clips;

    if (!clips || clips.length === 0) {
      gallery.innerHTML = `
        <div class="studio-card p-12 text-center text-gray-500 col-span-full">
          <i data-lucide="film" class="w-12 h-12 mx-auto mb-3 text-gray-600"></i>
          <h3 class="text-base font-semibold text-gray-300">No Clips Available Yet</h3>
          <p class="text-xs text-gray-500 mt-1">Wait for processing to finish or upload a new video.</p>
        </div>
      `;
      lucide.createIcons();
      return;
    }

    // If exactly 1 clip was generated (Single Best Moment Mode)
    if (clips.length === 1) {
      const c = clips[0];
      const startMin = Math.floor(c.start_time / 60);
      const startSec = Math.floor(c.start_time % 60);
      const timecode = `${startMin}:${startSec < 10 ? '0' : ''}${startSec}`;
      const videoSrc = c.rendered_clip_path ? getApiUrl(`/media/clips/${c.id}.mp4`) : '';

      gallery.innerHTML = `
        <div class="col-span-full studio-card p-6 sm:p-8 bg-white border border-[#E7E7E7] shadow-lg rounded-2xl">
          <div class="grid grid-cols-1 lg:grid-cols-12 gap-8 items-center">
            
            <!-- Left: 9:16 Vertical Video Player (5 cols) -->
            <div class="lg:col-span-5 flex flex-col items-center">
              <div class="w-full max-w-[320px] aspect-vertical-9-16 bg-black rounded-2xl overflow-hidden relative shadow-2xl border border-white/10 group">
                ${videoSrc ? `
                  <video src="${videoSrc}" class="w-full h-full object-contain" controls autoplay muted preload="auto" playsinline></video>
                ` : `
                  <div class="absolute inset-0 flex flex-col items-center justify-center p-6 text-center">
                    <i data-lucide="loader-2" class="w-10 h-10 text-[#111111] animate-spin mb-3"></i>
                    <p class="text-sm font-semibold text-white">Rendering 9:16 Vertical Short...</p>
                  </div>
                `}
                <div class="absolute top-3 left-3 bg-black/80 backdrop-blur-md px-2.5 py-1 rounded-lg text-xs font-bold text-white border border-white/10 flex items-center space-x-1.5">
                  <i data-lucide="award" class="w-3.5 h-3.5 text-amber-400"></i>
                  <span>#1 Best Moment</span>
                </div>
              </div>
            </div>

            <!-- Right: Highlight Details & Actions (7 cols) -->
            <div class="lg:col-span-7 space-y-5">
              <div class="flex flex-wrap items-center gap-2">
                <span class="badge-score-high px-3 py-1 rounded-full text-xs font-extrabold flex items-center space-x-1 shadow-md">
                  <i data-lucide="flame" class="w-3.5 h-3.5"></i>
                  <span>VIRAL SCORE: ${c.engagement_score || 95}/100</span>
                </span>
                <span class="bg-[#F1F1F1] text-[#111111] border border-[#E7E7E7] px-2.5 py-1 rounded-full text-xs font-semibold">
                  ${c.duration.toFixed(1)}s • Vertical 9:16
                </span>
                <span class="bg-[#F8F8F8] text-[#707070] border border-[#E7E7E7] px-2.5 py-1 rounded-full text-xs font-mono">
                  Timestamp: ${timecode}
                </span>
              </div>

              <div>
                <h3 class="text-2xl sm:text-3xl font-extrabold text-[#111111] leading-tight">
                  ${escapeHtml(c.title)}
                </h3>
              </div>

              <!-- Hook Banner Box -->
              ${c.hook ? `
                <div class="p-4 rounded-xl bg-[#F8F8F8] border-l-4 border-[#111111] space-y-1">
                  <div class="text-[10px] font-bold text-amber-500 uppercase tracking-wider flex items-center space-x-1">
                    <i data-lucide="zap" class="w-3 h-3"></i>
                    <span>Gemini Viral One-Liner</span>
                  </div>
                  <p class="text-sm text-[#111111] font-medium italic">"${escapeHtml(c.hook)}"</p>
                </div>
              ` : ''}

              <!-- Selection Reason & Details -->
              <div class="space-y-1.5">
                <div class="text-xs font-semibold text-[#707070] uppercase tracking-wider">AI Selection Analysis</div>
                <p class="text-sm text-[#707070] leading-relaxed">${escapeHtml(c.reason || c.description)}</p>
              </div>

              <!-- Action Buttons -->
              <div class="pt-4 border-t border-[#E7E7E7] flex flex-wrap items-center gap-3">
                <a href="${getApiUrl(`/api/clips/${c.id}/download`)}" download class="btn-primary px-6 py-3 text-sm flex items-center space-x-2">
                  <i data-lucide="download" class="w-4 h-4"></i>
                  <span>Download MP4 Clip</span>
                </a>
                <button onclick="openClipInEditor('${c.id}')" class="btn-secondary px-5 py-3 text-sm flex items-center space-x-2">
                  <i data-lucide="sliders" class="w-4 h-4"></i>
                  <span>Customize in Editor</span>
                </button>
              </div>
            </div>

          </div>
        </div>
      `;
      lucide.createIcons();

      // Populate Export Center List
      if (exportList) {
        exportList.innerHTML = `
          <div class="studio-card p-4 flex items-center justify-between bg-white border border-[#E7E7E7] rounded-xl shadow-sm">
            <div class="flex items-center space-x-4">
              <div class="w-8 h-8 rounded-lg bg-[#F1F1F1] text-[#111111] border border-[#E7E7E7] flex items-center justify-center font-bold text-xs">
                #1
              </div>
              <div>
                <h4 class="text-sm font-bold text-[#111111]">${escapeHtml(c.title)}</h4>
                <div class="flex items-center space-x-3 text-xs text-[#707070] mt-0.5">
                  <span>${c.duration.toFixed(1)}s</span>
                  <span>•</span>
                  <span>${c.aspect_ratio || '9:16'}</span>
                  <span>•</span>
                  <span class="text-emerald-400 font-medium">Ready for Download</span>
                </div>
              </div>
            </div>
            <div class="flex items-center space-x-3">
              <a href="${getApiUrl(`/api/clips/${c.id}/download`)}" download class="btn-primary px-4 py-2 text-xs flex items-center space-x-1.5">
                <i data-lucide="download" class="w-3.5 h-3.5"></i>
                <span>Download MP4</span>
              </a>
            </div>
          </div>
        `;
        lucide.createIcons();
      }
      return;
    }

    // Populate Gallery Grid (for multiple clips)
    gallery.innerHTML = clips.map((c, idx) => {
      const scoreBadge = c.engagement_score >= 80 ? "badge-score-high" : "badge-score-mid";
      const startMin = Math.floor(c.start_time / 60);
      const startSec = Math.floor(c.start_time % 60);
      const timecode = `${startMin}:${startSec < 10 ? '0' : ''}${startSec}`;

      // Video path or raw video
      const videoSrc = c.rendered_clip_path ? getApiUrl(`/media/clips/${c.id}.mp4`) : '';

      return `
        <div class="studio-card overflow-hidden flex flex-col justify-between hover:border-[#111111] transition bg-white border border-[#E7E7E7] rounded-2xl">
          <!-- Video Preview Container -->
          <div class="relative bg-black aspect-video flex items-center justify-center overflow-hidden border-b border-white/5">
            ${videoSrc ? `
              <video src="${videoSrc}" class="w-full h-full object-cover" controls preload="metadata"></video>
            ` : `
              <div class="text-center p-4">
                <i data-lucide="sparkles" class="w-7 h-7 mx-auto text-amber-500 mb-1"></i>
                <span class="text-xs text-gray-300 font-medium block">Ready to Render (9:16)</span>
                <button onclick="renderSpecificClip('${c.id}')" id="btn-render-${c.id}" class="mt-2 px-3 py-1 btn-primary text-xs inline-flex items-center space-x-1">
                  <i data-lucide="play" class="w-3 h-3"></i>
                  <span>Render Clip</span>
                </button>
              </div>
            `}
            <div class="absolute top-2.5 left-2.5 bg-black/70 backdrop-blur-md px-2 py-0.5 rounded text-[11px] font-bold text-white border border-white/10">
              #${c.clip_index || (idx + 1)}
            </div>
            <div class="absolute top-2.5 right-2.5 ${scoreBadge} px-2.5 py-0.5 rounded-full text-xs font-extrabold shadow-md">
              ★ ${c.engagement_score || 85}
            </div>
          </div>

          <!-- Card Content -->
          <div class="p-5 flex-1 flex flex-col justify-between space-y-3">
            <div class="space-y-2">
              <h3 class="text-base font-bold text-[#111111] line-clamp-2 leading-snug">${escapeHtml(c.title)}</h3>
              
              <!-- Hook Callout Box -->
              ${c.hook ? `
                <div class="bg-[#F8F8F8] border-l-2 border-[#111111] p-2 rounded-r text-xs text-[#111111] italic line-clamp-2">
                  "${escapeHtml(c.hook)}"
                </div>
              ` : ''}

              <p class="text-xs text-[#707070] line-clamp-2">${escapeHtml(c.reason || c.description)}</p>
            </div>

            <div class="pt-3 border-t border-[#E7E7E7] flex items-center justify-between">
              <span class="text-[11px] text-[#707070] font-mono">
                ${timecode} • ${c.duration.toFixed(1)}s
              </span>

              <div class="flex items-center space-x-2">
                <button onclick="openClipInEditor('${c.id}')" class="px-2.5 py-1.5 rounded-lg bg-[#F1F1F1] text-[#111111] hover:bg-[#111111] hover:text-white text-xs font-semibold transition flex items-center space-x-1">
                  <i data-lucide="sliders" class="w-3.5 h-3.5"></i>
                  <span>Edit</span>
                </button>
                <a href="${getApiUrl(`/api/clips/${c.id}/download`)}" download class="p-1.5 rounded-lg bg-[#F1F1F1] text-[#111111] hover:bg-[#EAEAEA] border border-[#E7E7E7] transition">
                  <i data-lucide="download" class="w-3.5 h-3.5"></i>
                </a>
              </div>
            </div>
          </div>
        </div>
      `;
    }).join("");

    // Populate Export Center List
    if (exportList) {
      exportList.innerHTML = clips.map((c) => {
        const isReady = Boolean(c.rendered_clip_path);
        return `
          <div class="studio-card p-4 flex items-center justify-between bg-white border border-[#E7E7E7] rounded-xl shadow-sm">
            <div class="flex items-center space-x-4">
              <div class="w-8 h-8 rounded-lg bg-[#F1F1F1] text-[#111111] border border-[#E7E7E7] flex items-center justify-center font-bold text-xs">
                #${c.clip_index}
              </div>
              <div>
                <h4 class="text-sm font-bold text-[#111111]">${escapeHtml(c.title)}</h4>
                <div class="flex items-center space-x-3 text-xs text-[#707070] mt-0.5">
                  <span>${c.duration.toFixed(1)}s</span>
                  <span>•</span>
                  <span>${c.aspect_ratio || '9:16'}</span>
                  <span>•</span>
                  <span class="${isReady ? 'text-emerald-400' : 'text-amber-400'} font-medium">
                    ${isReady ? 'Ready for Download' : 'Rendering'}
                  </span>
                </div>
              </div>
            </div>

            <div class="flex items-center space-x-3">
              <button onclick="openClipInEditor('${c.id}')" class="text-xs text-gray-400 hover:text-white px-3 py-1.5 rounded-lg border border-white/10 transition">
                Customize
              </button>
              <a href="${getApiUrl(`/api/clips/${c.id}/download`)}" download class="btn-primary px-4 py-2 text-xs flex items-center space-x-1.5">
                <i data-lucide="download" class="w-3.5 h-3.5"></i>
                <span>Download MP4</span>
              </a>
            </div>
          </div>
        `;
      }).join("");
    }

    // Populate Editor Selector Pills
    populateEditorClipPills(clips);

    lucide.createIcons();
  } catch (e) {
    console.error("Failed to load clips", e);
  }
}

async function renderSpecificClip(clipId) {
  const btn = document.getElementById(`btn-render-${clipId}`);
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i data-lucide="loader-2" class="w-3 h-3 animate-spin"></i><span>Rendering...</span>`;
    lucide.createIcons();
  }
  showToast("Rendering clip in vertical 9:16...", "info");

  try {
    const res = await fetch(`/api/clips/${clipId}/render`, { method: "POST" });
    if (!res.ok) throw new Error("Render request failed");

    // Poll until ready
    let tries = 0;
    const pollInterval = setInterval(async () => {
      tries++;
      try {
        const cRes = await fetch(`/api/clips/${clipId}`);
        if (cRes.ok) {
          const clipData = await cRes.json();
          if (clipData.status === "ready" && clipData.rendered_clip_path) {
            clearInterval(pollInterval);
            showToast("Clip rendered successfully!", "success");
            loadProjectClips(currentProjectId);
            return;
          }
        }
      } catch (e) {}

      if (tries > 30) {
        clearInterval(pollInterval);
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = `<i data-lucide="play" class="w-3 h-3"></i><span>Render Clip</span>`;
          lucide.createIcons();
        }
      }
    }, 1500);

  } catch (err) {
    showToast(`Error: ${err.message}`, "error");
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i data-lucide="play" class="w-3 h-3"></i><span>Render Clip</span>`;
      lucide.createIcons();
    }
  }
}

// 5. CLIP EDITOR CONTROLS
function populateEditorClipPills(clips) {
  const container = document.getElementById("editor-clip-selector");
  if (!container || !clips.length) return;

  container.innerHTML = clips.map(c => {
    const isSelected = c.id === currentEditingClipId;
    const activeClass = isSelected ? "bg-[#111111] text-white shadow-sm" : "bg-[#FFFFFF] text-[#707070] hover:text-[#111111] border border-[#E7E7E7]";
    return `
      <button onclick="openClipInEditor('${c.id}')" class="px-3 py-1.5 rounded-lg text-xs font-semibold transition ${activeClass}">
        Clip #${c.clip_index} (${Math.round(c.duration)}s)
      </button>
    `;
  }).join("");

  if (!currentEditingClipId && clips.length > 0) {
    openClipInEditor(clips[0].id);
  }
}

function openClipInEditor(clipId) {
  currentEditingClipId = clipId;
  const clip = currentClips.find(c => c.id === clipId);
  if (!clip) return;

  navigate("editor");

  // Re-highlight selector pills
  populateEditorClipPills(currentClips);

  // Set Inputs
  document.getElementById("edit-clip-title").value = clip.title || "";
  document.getElementById("edit-clip-hook").value = clip.hook || "";
  document.getElementById("edit-clip-start").value = clip.start_time.toFixed(1);
  document.getElementById("edit-clip-end").value = clip.end_time.toFixed(1);
  document.getElementById("edit-clip-aspect").value = clip.aspect_ratio || "9:16";
  document.getElementById("edit-clip-reframe").value = clip.reframe_strategy || "blur_background";
  document.getElementById("edit-clip-caption-style").value = clip.caption_style || "bold_yellow";
  document.getElementById("edit-clip-duration-badge").innerText = `Duration: ${clip.duration.toFixed(1)}s`;

  // Update Player Video Source
  const player = document.getElementById("editor-video-player");
  const wrapper = document.getElementById("editor-video-wrapper");
  if (player) {
    // If rendered clip exists, preview the rendered clip, otherwise preview original video
    if (clip.rendered_clip_path) {
      player.src = getApiUrl(`/media/clips/${clip.id}.mp4?t=${Date.now()}`);
    } else if (currentProject && currentProject.file_path) {
      player.src = getApiUrl(`/media/uploads/${currentProject.file_path.split(/[\\/]/).pop()}#t=${clip.start_time},${clip.end_time}`);
    }
  }

  // Update aspect ratio preview frame class
  if (wrapper) {
    wrapper.className = "w-full max-w-[340px] bg-black rounded-xl overflow-hidden relative shadow-2xl border border-white/10 transition-all duration-300";
    if (clip.aspect_ratio === "9:16") wrapper.classList.add("aspect-vertical-9-16");
    else if (clip.aspect_ratio === "1:1") wrapper.classList.add("aspect-square-1-1");
    else if (clip.aspect_ratio === "16:9") wrapper.classList.add("aspect-landscape-16-9");
    else wrapper.classList.add("aspect-vertical-9-16");
  }
}

function onTrimTimeChange() {
  const start = parseFloat(document.getElementById("edit-clip-start").value) || 0;
  const end = parseFloat(document.getElementById("edit-clip-end").value) || 0;
  if (end > start) {
    document.getElementById("edit-clip-duration-badge").innerText = `Duration: ${(end - start).toFixed(1)}s`;
  }
}

async function saveAndRerenderCurrentClip() {
  if (!currentEditingClipId) return;

  const start = parseFloat(document.getElementById("edit-clip-start").value);
  const end = parseFloat(document.getElementById("edit-clip-end").value);

  if (end <= start + 3.0) {
    showToast("Clip duration must be at least 3 seconds", "error");
    return;
  }

  const updates = {
    title: document.getElementById("edit-clip-title").value.trim(),
    hook: document.getElementById("edit-clip-hook").value.trim(),
    start_time: start,
    end_time: end,
    aspect_ratio: document.getElementById("edit-clip-aspect").value,
    reframe_strategy: document.getElementById("edit-clip-reframe").value,
    caption_style: document.getElementById("edit-clip-caption-style").value
  };

  try {
    showToast("Saving changes & re-rendering clip...", "info");
    
    // Save patch
    const patchRes = await fetch(`/api/clips/${currentEditingClipId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(updates)
    });
    if (!patchRes.ok) throw new Error("Failed to update clip metadata");

    // Trigger render
    const renderRes = await fetch(`/api/clips/${currentEditingClipId}/render`, { method: "POST" });
    if (!renderRes.ok) throw new Error("Failed to start re-render");

    showToast("Re-rendering clip with new settings! Check back in ~15 seconds.", "success");
    setTimeout(() => {
      if (currentProjectId) loadProjectClips(currentProjectId);
    }, 15000);
  } catch (e) {
    showToast(`Error: ${e.message}`, "error");
  }
}

function downloadCurrentEditingClip() {
  if (!currentEditingClipId) return;
  window.location.href = getApiUrl(`/api/clips/${currentEditingClipId}/download`);
}

function downloadAllZip() {
  if (!currentProjectId) {
    showToast("Please select a project first", "error");
    return;
  }
  showToast("Packaging all 10 clips into ZIP... download will begin shortly.", "info");
  window.location.href = getApiUrl(`/api/projects/${currentProjectId}/download-zip`);
}

// 6. SETTINGS
async function loadSettings() {
  const providerEl = document.getElementById("setting-active-provider");
  if (!providerEl) return;
  try {
    const res = await fetch("/api/settings");
    if (!res.ok) return;
    const s = await res.json();

    const geminiEl = document.getElementById("setting-gemini-key");
    if (geminiEl && s.gemini_api_key) geminiEl.placeholder = s.gemini_api_key;
    const openaiEl = document.getElementById("setting-openai-key");
    if (openaiEl && s.openai_api_key) openaiEl.placeholder = s.openai_api_key;
    const groqEl = document.getElementById("setting-groq-key");
    if (groqEl && s.groq_api_key) groqEl.placeholder = s.groq_api_key;

    if (s.preferred_provider) providerEl.value = s.preferred_provider;
    const numClipsEl = document.getElementById("setting-num-clips");
    if (numClipsEl && s.default_num_clips) numClipsEl.value = s.default_num_clips;
    const aspectEl = document.getElementById("setting-aspect-ratio");
    if (aspectEl && s.default_aspect_ratio) aspectEl.value = s.default_aspect_ratio;
    const minDurEl = document.getElementById("setting-min-dur");
    if (minDurEl && s.min_clip_duration) minDurEl.value = s.min_clip_duration;
    const maxDurEl = document.getElementById("setting-max-dur");
    if (maxDurEl && s.max_clip_duration) maxDurEl.value = s.max_clip_duration;

    const bannerEl = document.getElementById("setting-hook-banner");
    if (bannerEl && typeof s.add_hook_banner === "boolean") bannerEl.checked = s.add_hook_banner;
    const normEl = document.getElementById("setting-audio-norm");
    if (normEl && typeof s.audio_normalization === "boolean") normEl.checked = s.audio_normalization;
  } catch (e) {
    console.error("Failed to load settings", e);
  }
}

async function saveStudioSettings() {
  const gemini = document.getElementById("setting-gemini-key").value.trim();
  const openai = document.getElementById("setting-openai-key").value.trim();
  const groq = document.getElementById("setting-groq-key").value.trim();
  const provider = document.getElementById("setting-active-provider").value;
  const numClips = parseInt(document.getElementById("setting-num-clips").value) || 10;
  const aspect = document.getElementById("setting-aspect-ratio").value;
  const minDur = parseInt(document.getElementById("setting-min-dur").value) || 20;
  const maxDur = parseInt(document.getElementById("setting-max-dur").value) || 90;
  const hook = document.getElementById("setting-hook-banner").checked;
  const norm = document.getElementById("setting-audio-norm").checked;

  const payload = {
    preferred_provider: provider,
    default_num_clips: numClips,
    default_aspect_ratio: aspect,
    min_clip_duration: minDur,
    max_clip_duration: maxDur,
    add_hook_banner: hook,
    audio_normalization: norm
  };

  if (gemini) payload.gemini_api_key = gemini;
  if (openai) payload.openai_api_key = openai;
  if (groq) payload.groq_api_key = groq;

  try {
    const res = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    if (res.ok) {
      showToast("Studio settings saved successfully!", "success");
      loadSettings();
    } else {
      showToast("Failed to save settings", "error");
    }
  } catch (e) {
    showToast("Error saving settings", "error");
  }
}

// Helper: Escape HTML strings
function escapeHtml(str) {
  if (!str) return "";
  return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#039;");
}


// ============================================================================
// CLIPVERSE: ULTRA-SMOOTH LENIS SCROLL & 60FPS/120FPS CANVAS FRAME SCRUBBER
// Hardware-Accelerated Animation Pipeline
// ============================================================================

let lenisInstance = null;
function initSmoothScroll() {
  if (typeof Lenis === "undefined") return;
  try {
    lenisInstance = new Lenis({
      duration: 1.2,
      easing: (t) => Math.min(1, 1.001 - Math.pow(2, -10 * t)),
      orientation: 'vertical',
      gestureOrientation: 'vertical',
      smoothWheel: true,
      wheelMultiplier: 1.05,
      touchMultiplier: 1.6,
      infinite: false
    });

    if (typeof gsap !== "undefined" && typeof ScrollTrigger !== "undefined") {
      lenisInstance.on("scroll", ScrollTrigger.update);
      gsap.ticker.add((time) => {
        lenisInstance.raf(time * 1000);
      });
      gsap.ticker.lagSmoothing(0);
    } else {
      function raf(time) {
        if (lenisInstance) lenisInstance.raf(time);
        requestAnimationFrame(raf);
      }
      requestAnimationFrame(raf);
    }
  } catch (err) {
    console.warn("Smooth scroll initialization notice:", err);
  }
}

function initShowcaseMotion() {
  const card = document.getElementById("workflow-showcase-card");
  if (!card) return;

  card.addEventListener("mousemove", (e) => {
    const rect = card.getBoundingClientRect();
    const x = e.clientX - rect.left - rect.width / 2;
    const y = e.clientY - rect.top - rect.height / 2;
    const rotateX = (-y / rect.height) * 6;
    const rotateY = (x / rect.width) * 6;
    card.style.transform = `perspective(1000px) rotateX(${rotateX.toFixed(2)}deg) rotateY(${rotateY.toFixed(2)}deg) scale(1.008)`;
  });

  card.addEventListener("mouseleave", () => {
    card.style.transform = "perspective(1000px) rotateX(0deg) rotateY(0deg) scale(1)";
  });
}

function initScrollVideoEngine() {
  const container = document.getElementById("clipverse-hero-experience");
  const canvas = document.getElementById("clipverse-canvas");
  const video = document.getElementById("clipverse-bg-video");
  const scrubBar = document.getElementById("clipverse-scrub-bar");
  const scrubPct = document.getElementById("clipverse-scrub-pct");
  const hint = document.getElementById("scroll-down-hint");

  if (!container) return;

  const ctx = canvas ? canvas.getContext("2d", { alpha: false, desynchronized: true }) : null;
  const TOTAL_FRAMES = 178;
  const frameImages = new Array(TOTAL_FRAMES);
  const frameLoaded = new Array(TOTAL_FRAMES).fill(false);

  let targetProgress = 0;
  let smoothProgress = 0;
  let lastDrawnFrame = -1;
  let rafId = null;

  function getFramePath(i) {
    const num = String(i + 1).padStart(3, "0");
    return `/static/assets/frames/frame_${num}.webp`;
  }

  // Draw a frame to canvas with high-performance aspect fit
  function renderFrameToCanvas(img) {
    if (!ctx || !img) return;
    ctx.drawImage(img, 0, 0, 1280, 720);
  }

  // Find the closest loaded frame to prevent any blank frames during fast scrubbing
  function findClosestLoadedFrame(targetIdx) {
    if (frameLoaded[targetIdx]) return frameImages[targetIdx];
    for (let offset = 1; offset < 20; offset++) {
      if (targetIdx - offset >= 0 && frameLoaded[targetIdx - offset]) {
        return frameImages[targetIdx - offset];
      }
      if (targetIdx + offset < TOTAL_FRAMES && frameLoaded[targetIdx + offset]) {
        return frameImages[targetIdx + offset];
      }
    }
    return frameImages[0] || null;
  }

  // 1. Load initial frame 0 immediately
  const initialFrame = new Image();
  initialFrame.src = getFramePath(0);
  initialFrame.onload = () => {
    frameImages[0] = initialFrame;
    frameLoaded[0] = true;
    renderFrameToCanvas(initialFrame);
    if (canvas) canvas.classList.remove("opacity-0");
    startStratifiedPreload();
  };

  // 2. Stratified Preloader: Keyframes first, then fill in remaining
  function startStratifiedPreload() {
    // Pass 1: Every 4th frame (keyframes) for instant full-timeline response
    const keyframes = [];
    for (let i = 0; i < TOTAL_FRAMES; i += 4) {
      if (i !== 0) keyframes.push(i);
    }
    loadBatch(keyframes, () => {
      // Pass 2: Remaining frames in concurrency chunks
      const remaining = [];
      for (let i = 0; i < TOTAL_FRAMES; i++) {
        if (!frameLoaded[i]) remaining.push(i);
      }
      loadBatch(remaining);
    });
  }

  function loadBatch(indices, onComplete) {
    let completed = 0;
    const total = indices.length;
    if (total === 0) {
      if (onComplete) onComplete();
      return;
    }

    const concurrency = 16;
    let idx = 0;

    function next() {
      if (idx >= total) return;
      const frameIdx = indices[idx++];
      const img = new Image();
      img.src = getFramePath(frameIdx);
      img.onload = () => {
        frameImages[frameIdx] = img;
        frameLoaded[frameIdx] = true;
        completed++;
        if (completed === total && onComplete) onComplete();
        next();
      };
      img.onerror = () => {
        completed++;
        if (completed === total && onComplete) onComplete();
        next();
      };
    }

    for (let c = 0; c < Math.min(concurrency, total); c++) {
      next();
    }
  }

  // If video element exists, prepare as hardware-assisted fallback
  if (video) {
    video.pause();
    video.muted = true;
    video.currentTime = 0;
  }

  // High-Frequency RAF Loop with Linear Interpolation (Lerp) for Silky Smooth 60fps/120fps Scrubbing
  function frameScrubLoop() {
    // Instant, fluid response towards target progress with Apple-grade momentum
    const diff = targetProgress - smoothProgress;
    if (Math.abs(diff) > 0.00005) {
      smoothProgress += diff * 0.25;
    } else {
      smoothProgress = targetProgress;
    }

    const currentFrameIdx = Math.min(
      Math.max(Math.round(smoothProgress * (TOTAL_FRAMES - 1)), 0),
      TOTAL_FRAMES - 1
    );

    // Only draw when the frame index changes
    if (currentFrameIdx !== lastDrawnFrame) {
      lastDrawnFrame = currentFrameIdx;
      const imgToDraw = findClosestLoadedFrame(currentFrameIdx);
      if (imgToDraw) {
        renderFrameToCanvas(imgToDraw);
      } else if (video && video.duration && !video.seeking) {
        video.currentTime = smoothProgress * video.duration;
      }
    }

    // Scroll Hint Indicator
    if (hint) {
      hint.style.opacity = smoothProgress > 0.06 ? "0" : "1";
    }

    // Orchestrate 4 Progressive Story Beats
    updateStoryBeats(smoothProgress);

    rafId = requestAnimationFrame(frameScrubLoop);
  }
  rafId = requestAnimationFrame(frameScrubLoop);

  // GSAP ScrollTrigger Scrub
  if (typeof gsap !== "undefined" && typeof ScrollTrigger !== "undefined") {
    gsap.registerPlugin(ScrollTrigger);

    ScrollTrigger.create({
      trigger: container,
      start: "top top",
      end: "bottom bottom",
      scrub: 0.1, // Near-instant 1:1 synchronization with Lenis momentum
      onUpdate: (self) => {
        targetProgress = Math.min(Math.max(self.progress, 0), 1);
      }
    });
  } else {
    // Passive scroll listener fallback
    window.addEventListener("scroll", () => {
      const rect = container.getBoundingClientRect();
      const totalScroll = container.offsetHeight - window.innerHeight;
      if (totalScroll <= 0) return;
      const currentScroll = -rect.top;
      targetProgress = Math.min(Math.max(currentScroll / totalScroll, 0), 1);
    }, { passive: true });
  }

  // Refresh ScrollTrigger and viewport metrics on resize/orientation change
  window.addEventListener("resize", () => {
    if (typeof ScrollTrigger !== "undefined") {
      ScrollTrigger.refresh();
    }
  }, { passive: true });

  function updateStoryBeats(p) {
    const b1 = document.getElementById("story-beat-1");
    const b2 = document.getElementById("story-beat-2");
    const b3 = document.getElementById("story-beat-3");
    const b4 = document.getElementById("story-beat-4");

    // Beat 1: 0.00 to 0.22 (Long-Form Source)
    setBeatState(b1, p >= 0.0 && p <= 0.22);
    // Beat 2: 0.26 to 0.48 (AI Core Analysis)
    setBeatState(b2, p >= 0.26 && p <= 0.48);
    // Beat 3: 0.52 to 0.74 (50/50 Gaming Split & Captions)
    setBeatState(b3, p >= 0.52 && p <= 0.74);
    // Beat 4: 0.78 to 1.00 (CLIPVERSE Embossed Brand & Action)
    setBeatState(b4, p >= 0.78 && p <= 1.00);
  }

  function setBeatState(el, active) {
    if (!el) return;
    if (active) {
      el.classList.remove("opacity-0", "pointer-events-none", "translate-y-4");
      el.classList.add("opacity-100", "pointer-events-auto", "translate-y-0");
    } else {
      el.classList.remove("opacity-100", "pointer-events-auto", "translate-y-0");
      el.classList.add("opacity-0", "pointer-events-none", "translate-y-4");
    }
  }

  window.addEventListener("beforeunload", () => {
    targetProgress = 0;
    smoothProgress = 0;
  });
}