(() => {
  const URL_RE = /https?:\/\/[^\s<>"']+/gi;
  const ALLOWED_HOSTS = new Set([
    "tiktok.com",
    "www.tiktok.com",
    "m.tiktok.com",
    "vm.tiktok.com",
    "vt.tiktok.com",
    "t.tiktok.com",
  ]);

  let activeTab = "single";
  let selectedQuality = "best";
  let pollTimer = null;
  let deferredInstallPrompt = null;
  let hasFfmpeg = true;

  const $ = (id) => document.getElementById(id);

  const tabSingle = $("tab-single");
  const tabBatch = $("tab-batch");
  const paneSingle = $("pane-single");
  const paneBatch = $("pane-batch");
  const singleUrl = $("single-url");
  const batchUrls = $("batch-urls");
  const batchCount = $("batch-count");
  const downloadBtn = $("download-btn");
  const cancelBtn = $("cancel-btn");
  const envHint = $("env-hint");
  const progressPanel = $("progress-panel");
  const progressTitle = $("progress-title");
  const progressPercent = $("progress-percent");
  const progressFill = $("progress-fill");
  const progressBarRole = $("progress-bar-role");
  const progressMeta = $("progress-meta");
  const logList = $("log-list");
  const filesList = $("files-list");
  const toastEl = $("toast");
  const installBtn = $("install-btn");

  let toastTimer = null;
  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toastEl.hidden = true;
    }, 3000);
  }

  function isValidTikTokUrl(raw) {
    try {
      const parsed = new URL(raw.trim());
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
      const host = parsed.hostname.toLowerCase().replace(/\.$/, "");
      return ALLOWED_HOSTS.has(host) || host.endsWith(".tiktok.com");
    } catch {
      return false;
    }
  }

  function extractUrls(text) {
    const valid = [];
    const seen = new Set();
    let invalid = 0;

    for (const line of text.split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith("#")) continue;
      const matches = trimmed.match(URL_RE);
      if (!matches) {
        invalid += 1;
        continue;
      }
      for (const candidate of matches) {
        const cleaned = candidate.replace(/[.,;:!?)\]\}]+$/, "");
        if (isValidTikTokUrl(cleaned)) {
          if (!seen.has(cleaned)) {
            seen.add(cleaned);
            valid.push(cleaned);
          }
        } else {
          invalid += 1;
        }
      }
    }
    return { valid, invalid };
  }

  function formatValidCount(n) {
    if (n === 0) return "لا توجد روابط صالحة";
    if (n === 1) return "رابط واحد صالح";
    if (n === 2) return "رابطان صالحان";
    if (n <= 10) return `${n} روابط صالحة`;
    return `${n} رابطاً صالحاً`;
  }

  function updateBatchCount() {
    const { valid, invalid } = extractUrls(batchUrls.value);
    const label = formatValidCount(valid.length);
    if (invalid > 0) {
      batchCount.textContent = `${label} · ${invalid} غير صالحة`;
    } else {
      batchCount.textContent = label;
    }
  }

  function switchTab(nextTab) {
    activeTab = nextTab;
    const isSingle = nextTab === "single";
    tabSingle.classList.toggle("active", isSingle);
    tabSingle.setAttribute("aria-selected", String(isSingle));
    tabBatch.classList.toggle("active", !isSingle);
    tabBatch.setAttribute("aria-selected", String(!isSingle));
    paneSingle.hidden = !isSingle;
    paneBatch.hidden = isSingle;
  }

  tabSingle.addEventListener("click", () => switchTab("single"));
  tabBatch.addEventListener("click", () => switchTab("batch"));

  $("paste-single-btn").addEventListener("click", async () => {
    try {
      const text = (await navigator.clipboard.readText()).trim();
      if (text) {
        singleUrl.value = text;
        showToast("تم لصق الرابط");
      } else {
        showToast("الحافظة فارغة");
      }
    } catch {
      singleUrl.focus();
      showToast("اضغط مطولاً داخل الحقل واختر لصق");
    }
  });

  $("clear-single-btn").addEventListener("click", () => {
    singleUrl.value = "";
    singleUrl.focus();
  });

  $("paste-batch-btn").addEventListener("click", async () => {
    try {
      const text = (await navigator.clipboard.readText()).trim();
      if (!text) {
        showToast("الحافظة فارغة");
        return;
      }
      batchUrls.value = batchUrls.value.trim() ? `${batchUrls.value.trim()}\n${text}` : text;
      updateBatchCount();
      showToast("تمت إضافة الرابط");
    } catch {
      batchUrls.focus();
      showToast("اضغط مطولاً داخل المربع واختر لصق");
    }
  });

  $("clear-batch-btn").addEventListener("click", () => {
    batchUrls.value = "";
    updateBatchCount();
    batchUrls.focus();
  });

  batchUrls.addEventListener("input", updateBatchCount);
  singleUrl.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      startDownload();
    }
  });

  document.querySelectorAll(".quality-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const q = btn.dataset.quality;
      if (q === "mp3" && !hasFfmpeg) {
        showToast("تحويل MP3 يحتاج تثبيت FFmpeg في Termux");
      }
      selectedQuality = q;
      document.querySelectorAll(".quality-btn").forEach((other) => {
        const active = other === btn;
        other.classList.toggle("active", active);
        other.setAttribute("aria-checked", String(active));
      });
    });
  });

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes <= 0) return "0 KB";
    if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }

  function formatDate(ts) {
    try {
      return new Intl.DateTimeFormat("ar", {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }).format(new Date(ts * 1000));
    } catch {
      return "";
    }
  }

  function setBusy(busy) {
    downloadBtn.disabled = busy;
    downloadBtn.textContent = busy ? "جاري التحميل…" : "بدء التحميل";
    cancelBtn.hidden = !busy;
  }

  function renderStatus(state) {
    if (!state) return;
    if (state.running || state.logs?.length || state.finished) {
      progressPanel.hidden = false;
    }

    const pct = Math.max(0, Math.min(100, Math.round(state.percent || 0)));
    progressFill.style.width = `${pct}%`;
    progressPercent.textContent = `${pct}%`;
    progressBarRole.setAttribute("aria-valuenow", String(pct));

    if (state.running) {
      const idx = state.item_index || 1;
      const total = state.total_items || 1;
      progressTitle.textContent =
        total > 1 ? `جاري تحميل (${idx} من ${total})` : "جاري التحميل…";
      const metaParts = [];
      if (state.speed) metaParts.push(state.speed);
      if (state.eta) metaParts.push(`المتبقي: ${state.eta}`);
      progressMeta.textContent = metaParts.join(" · ");
      setBusy(true);
    } else {
      setBusy(false);
      if (state.cancelled) {
        progressTitle.textContent = "تم إيقاف التحميل";
      } else if (state.error) {
        progressTitle.textContent = "تعذّر إكمال التحميل";
      } else if (state.finished) {
        progressTitle.textContent = `اكتمل (نجح: ${state.succeeded} · فشل: ${state.failed})`;
      }
      progressMeta.textContent = state.error || "";
    }

    logList.replaceChildren();
    for (const entry of state.logs || []) {
      const li = document.createElement("li");
      li.className = "log-item";
      if (entry.level === "ok") li.classList.add("ok");
      if (entry.level === "err") li.classList.add("err");
      li.textContent = entry.message;
      logList.appendChild(li);
    }
    logList.scrollTop = logList.scrollHeight;
  }

  function stopPolling() {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  let pollErrors = 0;

  async function fetchWithTimeout(url, options = {}, timeoutMs = 10000) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      return await fetch(url, { ...options, signal: controller.signal });
    } finally {
      clearTimeout(timer);
    }
  }

  async function pollOnce() {
    try {
      const res = await fetchWithTimeout("/api/status", { cache: "no-store" }, 8000);
      if (!res.ok) return;
      pollErrors = 0;
      const state = await res.json();
      renderStatus(state);
      if (!state.running) {
        stopPolling();
        await loadFiles();
        if (state.finished && !state.cancelled) {
          showToast(
            state.failed > 0
              ? `اكتمل مع ${state.failed} أخطاء`
              : "تم حفظ الملفات في هاتفك"
          );
        }
      }
      return state;
    } catch {
      pollErrors += 1;
      if (pollErrors >= 6) {
        stopPolling();
        setBusy(false);
        showToast("انقطع الاتصال بـ Termux — تأكد أنه ما زال يعمل");
      }
      return null;
    }
  }

  function startPolling() {
    pollErrors = 0;
    stopPolling();
    pollTimer = setInterval(pollOnce, 800);
  }

  async function startDownload() {
    let urlsText = "";
    if (activeTab === "single") {
      const val = singleUrl.value.trim();
      if (!val) {
        showToast("أدخل رابط الفيديو أولاً");
        singleUrl.focus();
        return;
      }
      const { valid } = extractUrls(val);
      if (valid.length === 0) {
        showToast("الرابط ليس رابط تيك توك صالحاً");
        return;
      }
      urlsText = valid[0];
    } else {
      const { valid } = extractUrls(batchUrls.value);
      if (valid.length === 0) {
        showToast("أضف رابط تيك توك صالحاً على الأقل");
        batchUrls.focus();
        return;
      }
      urlsText = valid.join("\n");
    }

    if (selectedQuality === "mp3" && !hasFfmpeg) {
      showToast("تحويل MP3 يتطلب تثبيت FFmpeg");
      return;
    }

    setBusy(true);
    progressPanel.hidden = false;
    progressTitle.textContent = "جاري الاتصال بالخادم…";
    progressFill.style.width = "0%";
    progressPercent.textContent = "0%";
    progressMeta.textContent = "";
    logList.replaceChildren();
    progressPanel.scrollIntoView({ behavior: "smooth", block: "nearest" });

    try {
      const res = await fetchWithTimeout(
        "/api/download",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ urls: urlsText, quality: selectedQuality }),
        },
        12000
      );
      const data = await res.json();
      if (!res.ok) {
        setBusy(false);
        showToast(data.error || "تعذّر بدء التحميل");
        progressTitle.textContent = "خطأ";
        progressMeta.textContent = data.error || "";
        return;
      }
      if (data.state) {
        renderStatus(data.state);
      }
      startPolling();
    } catch (err) {
      setBusy(false);
      const isTimeout = err && err.name === "AbortError";
      const msg = isTimeout
        ? "خادم Termux لم يستجب — افتح Termux وتأكد أنه غير متوقف"
        : "تعذّر الاتصال بخادم التطبيق داخل Termux";
      showToast(msg);
      progressTitle.textContent = "تعذّر الاتصال";
      progressMeta.textContent = "افتح Termux وتأكد أن التطبيق ما زال يعمل ثم حاول مجدداً.";
    }
  }

  downloadBtn.addEventListener("click", startDownload);

  cancelBtn.addEventListener("click", async () => {
    try {
      await fetch("/api/cancel", { method: "POST" });
      showToast("جاري الإيقاف…");
    } catch {
      showToast("تعذّر إرسال طلب الإيقاف");
    }
  });

  async function loadInfo() {
    try {
      const res = await fetch("/api/info", { cache: "no-store" });
      if (!res.ok) return;
      const info = await res.json();
      hasFfmpeg = Boolean(info.has_ffmpeg);
      const ffmpegNote = hasFfmpeg ? "FFmpeg جاهز (يدعم MP3)" : "FFmpeg غير مثبت (مطلوب لـ MP3)";
      envHint.replaceChildren();
      const pathLine = document.createElement("span");
      pathLine.className = "env-line";
      pathLine.append("مجلد الحفظ: ");
      const bdi = document.createElement("bdi");
      bdi.dir = "ltr";
      bdi.textContent = info.output_dir;
      pathLine.appendChild(bdi);
      const statusLine = document.createElement("span");
      statusLine.className = "env-line";
      statusLine.textContent = ffmpegNote;
      envHint.append(pathLine, statusLine);
    } catch {
      envHint.textContent = "تأكد أن التطبيق يعمل داخل Termux";
    }
  }

  async function loadFiles() {
    try {
      const res = await fetch("/api/files", { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      const files = data.files || [];
      filesList.replaceChildren();
      if (files.length === 0) {
        const empty = document.createElement("li");
        empty.className = "empty-state";
        empty.textContent = "لا توجد ملفات محمّلة بعد.";
        filesList.appendChild(empty);
        return;
      }

      for (const file of files) {
        const li = document.createElement("li");
        li.className = "file-row";

        const info = document.createElement("div");
        info.className = "file-info";

        const nameEl = document.createElement("span");
        nameEl.className = "file-name";
        nameEl.textContent = file.name;

        const metaEl = document.createElement("span");
        metaEl.className = "file-meta";
        const kind = file.name.toLowerCase().endsWith(".mp3") ? "صوت MP3" : "فيديو";
        metaEl.textContent = `${kind} · ${formatBytes(file.size)} · ${formatDate(file.mtime)}`;

        info.appendChild(nameEl);
        info.appendChild(metaEl);

        const actions = document.createElement("div");
        actions.className = "file-actions";

        const openLink = document.createElement("a");
        openLink.className = "file-btn";
        openLink.href = `/api/file/${encodeURIComponent(file.name)}`;
        openLink.target = "_blank";
        openLink.rel = "noopener";
        openLink.textContent = "تشغيل";

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "file-btn delete";
        delBtn.textContent = "حذف";
        delBtn.addEventListener("click", async () => {
          if (!confirm(`هل تريد حذف الملف؟\n${file.name}`)) return;
          try {
            const delRes = await fetch(`/api/file/${encodeURIComponent(file.name)}`, {
              method: "DELETE",
            });
            if (delRes.ok) {
              showToast("تم حذف الملف");
              await loadFiles();
            } else {
              showToast("تعذّر حذف الملف");
            }
          } catch {
            showToast("حدث خطأ أثناء الحذف");
          }
        });

        actions.appendChild(openLink);
        actions.appendChild(delBtn);
        li.appendChild(info);
        li.appendChild(actions);
        filesList.appendChild(li);
      }
    } catch {
      // ignore transient network errors
    }
  }

  $("refresh-files-btn").addEventListener("click", async () => {
    await loadFiles();
    showToast("تم تحديث القائمة");
  });

  // PWA install prompt
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredInstallPrompt = event;
    installBtn.hidden = false;
  });

  installBtn.addEventListener("click", async () => {
    if (!deferredInstallPrompt) return;
    deferredInstallPrompt.prompt();
    await deferredInstallPrompt.userChoice;
    deferredInstallPrompt = null;
    installBtn.hidden = true;
  });

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    });
  }

  loadInfo();
  loadFiles();
  pollOnce().then((state) => {
    if (state && state.running) startPolling();
  });
})();
