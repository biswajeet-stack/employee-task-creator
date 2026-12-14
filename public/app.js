const plansContainer = document.getElementById("plans-container");
const planForm = document.getElementById("plan-form");
const statusFilter = document.getElementById("status-filter");
const generateBtn = document.getElementById("generate-btn");

const STORAGE_KEY = "employee_task_creator_plans_v1";
let cachedPlans = [];
let useStaticMode = false;
const messageModeByPlan = {};

function uid() {
  return (crypto.randomUUID && crypto.randomUUID()) || `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function ordinalDateLabel(d = new Date()) {
  const day = d.getDate();
  const suffix =
    day >= 11 && day <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" }[day % 10] || "th");
  const month = d.toLocaleString("en-US", { month: "long" });
  return `${day}${suffix} ${month} ${d.getFullYear()}`;
}

function computeStats(plan) {
  const tasks = plan.tasks || [];
  const total = tasks.length;
  if (!total) return { total: 0, completed: 0, in_progress: 0, pending: 0, percent: 0 };
  const completed = tasks.filter((t) => t.status === "completed").length;
  const in_progress = tasks.filter((t) => t.status === "in_progress").length;
  const pending = total - completed - in_progress;
  const percent = Math.round(tasks.reduce((acc, t) => acc + Number(t.progress || 0), 0) / total);
  return { total, completed, in_progress, pending, percent };
}

function buildMessages(plan) {
  const dateLabel = plan.dateLabel || ordinalDateLabel(new Date(plan.createdAt));
  const tasks = plan.tasks || [];
  const dailyPlain = [`Daily To-Do | ${dateLabel}`, ""];
  const dailyMarkdown = [`**Daily To-Do | ${dateLabel}**`, ""];
  const progressPlain = [`Progress Update | ${dateLabel} (${plan.employeeName})`, ""];

  for (const t of tasks) {
    const cat = t.category || "Task";
    dailyPlain.push(`• ${cat}: ${t.title}`);
    dailyMarkdown.push(`• **${cat}:** ${t.title}`);
    const tag =
      t.status === "completed"
        ? "[Done]"
        : t.status === "in_progress"
          ? `[In Progress - ${t.progress}%]`
          : "[Pending]";
    progressPlain.push(`• ${tag} ${cat}: ${t.title}`);
  }
  return {
    dailyPlain: dailyPlain.join("\n"),
    dailyMarkdown: dailyMarkdown.join("\n"),
    progressPlain: progressPlain.join("\n"),
  };
}

function staticParseStatement(statement) {
  const parts = statement
    .replace(/\s+/g, " ")
    .trim()
    .split(/(?:\r?\n|;|(?:\s*,?\s+(?:and\s+then|then)\s+)|,\s+(?=[a-z])|(?:\s*\d+\.\s+))/i)
    .map((p) =>
      p
        .trim()
        .replace(/^[,.\-•*\s]+|[,.\-•*\s]+$/g, "")
        .replace(/^(?:i\s+will|i'll|i\s+need\s+to|i\s+am\s+going\s+to|we\s+will|also|to)\s+/i, "")
        .trim()
    )
    .filter((p) => p.length >= 3);

  const items = parts.length ? parts : [statement.trim()];
  return items.map((raw) => {
    const title = raw.charAt(0).toUpperCase() + raw.slice(1);
    const low = title.toLowerCase();
    let category = "General Task";
    let resources = [
      {
        id: uid(),
        title: "Task Execution & Focus Guide",
        url: "checklist://general",
        kind: "checklist",
        description: "Break the task into a 15-minute first step, define 'done', and update progress once complete.",
      },
    ];
    if (/(phantombuster|outbound|connection|lead|crm|zoho|newsletter)/i.test(low)) {
      category = "CRM & Outbound";
      resources = [
        {
          id: uid(),
          title: "CRM & Outbound Data Hygiene Checklist",
          url: "checklist://crm",
          kind: "checklist",
          description: "1) Export/sync accepted connections 2) Deduplicate contacts 3) Verify workspace.",
        },
      ];
    } else if (/(content|pillar|brand|social|copy)/i.test(low)) {
      category = "Content Strategy";
      resources = [
        {
          id: uid(),
          title: "Brand Content Pillars Template",
          url: "template://content-pillars",
          kind: "template",
          description: "Define 3-4 core themes, audience pain points, content formats, and cadence.",
        },
      ];
    } else if (/(campaign|ideate|strategy|interbiz)/i.test(low)) {
      category = "Campaign Planning";
      resources = [
        {
          id: uid(),
          title: "Campaign Ideation Brief",
          url: "template://campaign-brief",
          kind: "template",
          description: "Outline objective, audience segment, core hook, channel mix, and KPI.",
        },
      ];
    }
    return {
      id: uid(),
      category,
      title,
      status: "pending",
      progress: 0,
      notes: "",
      resources,
      updatedAt: new Date().toISOString(),
    };
  });
}

function readLocalPlans() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
  } catch {
    return [];
  }
}

function writeLocalPlans(plans) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(plans));
}

async function detectBackend() {
  try {
    const res = await fetch("./api/health", { cache: "no-store" });
    if (res.ok) {
      useStaticMode = false;
      return;
    }
  } catch {
    // Static host (e.g. GitHub Pages)
  }
  useStaticMode = true;
}

async function api(path, options = {}) {
  const res = await fetch(`.${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function updateGlobalKpis(plans) {
  const totalPlans = plans.length;
  let totalTasks = 0;
  let doneTasks = 0;
  let pctSum = 0;

  for (const p of plans) {
    for (const t of p.tasks || []) {
      totalTasks += 1;
      if (t.status === "completed") doneTasks += 1;
      pctSum += Number(t.progress || 0);
    }
  }

  document.getElementById("kpi-plans").textContent = String(totalPlans);
  document.getElementById("kpi-done").textContent = `${doneTasks} / ${totalTasks}`;
  document.getElementById("kpi-percent").textContent =
    totalTasks > 0 ? `${Math.round(pctSum / totalTasks)}%` : "0%";
}

function renderResourceLink(res) {
  const isExternal = /^https?:\/\//i.test(res.url || "");
  if (isExternal) {
    return `<a href="${escapeHtml(res.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(res.title)}</a>`;
  }
  return `<strong>${escapeHtml(res.title)}</strong>`;
}

function renderMessageBox(plan) {
  const mode = messageModeByPlan[plan.id] || "daily";
  const dateLabel = plan.dateLabel || ordinalDateLabel(new Date(plan.createdAt));
  const tasks = plan.tasks || [];

  const listHtml = tasks
    .map((t) => {
      const cat = escapeHtml(t.category || "Task");
      const title = escapeHtml(t.title || "");
      if (mode === "progress") {
        const statusLabel =
          t.status === "completed"
            ? "[Done]"
            : t.status === "in_progress"
              ? `[In Progress - ${t.progress}%]`
              : "[Pending]";
        return `<li><strong>${statusLabel} ${cat}:</strong> ${title}</li>`;
      }
      return `<li><strong>${cat}:</strong> ${title}</li>`;
    })
    .join("");

  const heading =
    mode === "progress"
      ? `Progress Update | ${escapeHtml(dateLabel)} (${escapeHtml(plan.employeeName)})`
      : `Daily To-Do | ${escapeHtml(dateLabel)}`;

  return `
    <div class="message-box">
      <div class="message-box-top">
        <div class="message-tabs">
          <button type="button" class="msg-tab ${mode === "daily" ? "active" : ""}" data-plan-id="${escapeHtml(plan.id)}" data-mode="daily">Daily To-Do Message</button>
          <button type="button" class="msg-tab ${mode === "progress" ? "active" : ""}" data-plan-id="${escapeHtml(plan.id)}" data-mode="progress">Progress Update</button>
        </div>
        <div class="message-copy-actions">
          <button type="button" class="copy-btn" data-plan-id="${escapeHtml(plan.id)}" data-format="plain">Copy Text</button>
          <button type="button" class="copy-btn" data-plan-id="${escapeHtml(plan.id)}" data-format="markdown">Copy Markdown</button>
        </div>
      </div>
      <div class="message-preview-title">${heading}</div>
      <ul class="message-preview-list">${listHtml}</ul>
    </div>`;
}

function renderPlans() {
  updateGlobalKpis(cachedPlans);
  const filter = statusFilter.value;

  if (!cachedPlans.length) {
    plansContainer.innerHTML = `
      <div class="card">
        <p class="muted">No employee plans yet. Write your rough work notes above — AI will polish the sentences, format your Daily To-Do message, and attach helpful resources.</p>
      </div>`;
    return;
  }

  plansContainer.innerHTML = cachedPlans
    .map((plan) => {
      const visibleTasks = (plan.tasks || []).filter(
        (t) => filter === "all" || t.status === filter
      );
      const stats = plan.stats || computeStats(plan);
      const engineBadge =
        plan.engine === "gemini"
          ? `<span class="engine-badge">AI Formatted</span>`
          : "";

      return `
        <article class="plan-card" data-plan-id="${escapeHtml(plan.id)}">
          <div class="plan-top">
            <div>
              <strong>${escapeHtml(plan.employeeName)}</strong>
              <span class="plan-meta">• ${escapeHtml(plan.department)} • ${new Date(plan.createdAt).toLocaleString()}</span>
              ${engineBadge}
            </div>
            <button type="button" class="btn-ghost delete-plan-btn" data-plan-id="${escapeHtml(plan.id)}">Delete Plan</button>
          </div>

          <div class="plan-statement">"${escapeHtml(plan.statement)}"</div>

          ${renderMessageBox(plan)}

          <div class="progress-wrap">
            <div class="progress-label-row">
              <span>${stats.completed} of ${stats.total} tasks completed</span>
              <strong>${stats.percent}%</strong>
            </div>
            <div class="progress-bar">
              <div class="progress-fill" style="width: ${stats.percent}%"></div>
            </div>
          </div>

          <div class="task-list">
            ${
              visibleTasks.length
                ? visibleTasks.map((task) => renderTask(task)).join("")
                : `<p class="muted-small">No tasks match the "${escapeHtml(filter)}" filter.</p>`
            }
          </div>
        </article>`;
    })
    .join("");
}

function renderTask(task) {
  const resources = (task.resources || [])
    .map(
      (r) => `
      <div class="resource-item">
        <div class="resource-title-row">
          <span class="resource-kind">${escapeHtml(r.kind || "resource")}</span>
          ${renderResourceLink(r)}
        </div>
        ${r.description ? `<p class="resource-desc">${escapeHtml(r.description)}</p>` : ""}
      </div>`
    )
    .join("");

  const categoryBadge = task.category
    ? `<span class="task-category-badge">${escapeHtml(task.category)}</span>`
    : "";

  return `
    <div class="task-item ${task.status === "completed" ? "completed" : ""}" data-task-id="${escapeHtml(task.id)}">
      <div class="task-head">
        <span class="task-title">${categoryBadge}${escapeHtml(task.title)}</span>
        <div class="task-controls">
          <select class="task-status-select" data-task-id="${escapeHtml(task.id)}">
            <option value="pending" ${task.status === "pending" ? "selected" : ""}>Pending</option>
            <option value="in_progress" ${task.status === "in_progress" ? "selected" : ""}>In Progress</option>
            <option value="completed" ${task.status === "completed" ? "selected" : ""}>Completed</option>
          </select>
          <button type="button" class="btn-ghost delete-task-btn" data-task-id="${escapeHtml(task.id)}" title="Remove task">✕</button>
        </div>
      </div>

      <div class="task-slider-row">
        <span>Progress:</span>
        <input type="range" min="0" max="100" step="10" value="${Number(task.progress || 0)}" class="task-progress-range" data-task-id="${escapeHtml(task.id)}" />
        <strong>${Number(task.progress || 0)}%</strong>
      </div>

      <div class="resources-box">
        <div class="resources-head">
          <span>Helpful Resources (${(task.resources || []).length})</span>
          <button type="button" class="btn-ghost toggle-add-res" data-task-id="${escapeHtml(task.id)}">+ Add Resource</button>
        </div>
        <div class="resource-list">${resources}</div>
        <form class="add-resource-form" data-task-id="${escapeHtml(task.id)}" style="display:none;">
          <input type="text" name="title" placeholder="Resource title" required />
          <input type="text" name="url" placeholder="URL or note (optional)" />
          <button type="submit" class="btn-primary">Add</button>
        </form>
      </div>
    </div>`;
}

async function loadPlans() {
  if (useStaticMode) {
    cachedPlans = readLocalPlans().map((p) => ({
      ...p,
      stats: computeStats(p),
      messages: buildMessages(p),
    }));
    renderPlans();
    return;
  }
  const data = await api("/api/plans");
  cachedPlans = data.plans || [];
  renderPlans();
}

planForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const employeeName = document.getElementById("employee-name").value.trim() || "Employee";
  const department = document.getElementById("department").value.trim() || "General";
  const statement = document.getElementById("statement-input").value.trim();
  if (!statement) return;

  generateBtn.disabled = true;
  const prevLabel = generateBtn.textContent;
  generateBtn.textContent = useStaticMode ? "Formatting tasks..." : "AI is formatting tasks...";

  try {
    if (useStaticMode) {
      const plans = readLocalPlans();
      const newPlan = {
        id: uid(),
        employeeName,
        department,
        statement,
        dateLabel: ordinalDateLabel(),
        engine: "local",
        createdAt: new Date().toISOString(),
        tasks: staticParseStatement(statement),
      };
      plans.unshift(newPlan);
      writeLocalPlans(plans);
    } else {
      await api("/api/plans", {
        method: "POST",
        body: JSON.stringify({ employeeName, department, statement }),
      });
    }
    document.getElementById("statement-input").value = "";
    await loadPlans();
  } finally {
    generateBtn.disabled = false;
    generateBtn.textContent = prevLabel;
  }
});

document.querySelectorAll(".chip-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.getElementById("statement-input").value = btn.dataset.example || "";
  });
});

statusFilter.addEventListener("change", renderPlans);

plansContainer.addEventListener("change", async (e) => {
  const taskId = e.target.dataset.taskId;
  if (!taskId) return;

  if (useStaticMode) {
    const plans = readLocalPlans();
    for (const p of plans) {
      const t = (p.tasks || []).find((x) => x.id === taskId);
      if (!t) continue;
      if (e.target.classList.contains("task-status-select")) {
        t.status = e.target.value;
        t.progress = t.status === "completed" ? 100 : t.status === "pending" ? 0 : t.progress || 50;
      } else if (e.target.classList.contains("task-progress-range")) {
        t.progress = Number(e.target.value);
        if (t.progress === 100) t.status = "completed";
        else if (t.progress > 0 && t.status === "pending") t.status = "in_progress";
        else if (t.progress === 0 && t.status === "completed") t.status = "pending";
      }
      writeLocalPlans(plans);
      await loadPlans();
      return;
    }
    return;
  }

  if (e.target.classList.contains("task-status-select")) {
    await api(`/api/tasks/${taskId}`, {
      method: "PATCH",
      body: JSON.stringify({ status: e.target.value }),
    });
    await loadPlans();
  } else if (e.target.classList.contains("task-progress-range")) {
    await api(`/api/tasks/${taskId}`, {
      method: "PATCH",
      body: JSON.stringify({ progress: Number(e.target.value) }),
    });
    await loadPlans();
  }
});

plansContainer.addEventListener("click", async (e) => {
  if (e.target.classList.contains("msg-tab")) {
    messageModeByPlan[e.target.dataset.planId] = e.target.dataset.mode;
    renderPlans();
    return;
  }

  if (e.target.classList.contains("copy-btn")) {
    const planId = e.target.dataset.planId;
    const format = e.target.dataset.format;
    const plan = cachedPlans.find((p) => p.id === planId);
    if (!plan || !plan.messages) return;
    const mode = messageModeByPlan[planId] || "daily";
    const textToCopy =
      mode === "progress"
        ? plan.messages.progressPlain
        : format === "markdown"
          ? plan.messages.dailyMarkdown
          : plan.messages.dailyPlain;
    await navigator.clipboard.writeText(textToCopy);
    const prev = e.target.textContent;
    e.target.textContent = "Copied!";
    setTimeout(() => {
      e.target.textContent = prev;
    }, 1400);
    return;
  }

  if (e.target.classList.contains("delete-plan-btn")) {
    const planId = e.target.dataset.planId;
    if (useStaticMode) {
      writeLocalPlans(readLocalPlans().filter((p) => p.id !== planId));
    } else {
      await api(`/api/plans/${planId}`, { method: "DELETE" });
    }
    await loadPlans();
  } else if (e.target.classList.contains("delete-task-btn")) {
    const taskId = e.target.dataset.taskId;
    if (useStaticMode) {
      const plans = readLocalPlans();
      plans.forEach((p) => {
        p.tasks = (p.tasks || []).filter((t) => t.id !== taskId);
      });
      writeLocalPlans(plans);
    } else {
      await api(`/api/tasks/${taskId}`, { method: "DELETE" });
    }
    await loadPlans();
  } else if (e.target.classList.contains("toggle-add-res")) {
    const form = plansContainer.querySelector(
      `.add-resource-form[data-task-id="${e.target.dataset.taskId}"]`
    );
    if (form) {
      form.style.display = form.style.display === "none" ? "grid" : "none";
    }
  }
});

plansContainer.addEventListener("submit", async (e) => {
  if (!e.target.classList.contains("add-resource-form")) return;
  e.preventDefault();
  const taskId = e.target.dataset.taskId;
  const title = e.target.elements.title.value.trim();
  const url = e.target.elements.url.value.trim();
  if (!title) return;

  if (useStaticMode) {
    const plans = readLocalPlans();
    for (const p of plans) {
      const t = (p.tasks || []).find((x) => x.id === taskId);
      if (t) {
        t.resources = t.resources || [];
        t.resources.push({ id: uid(), title, url: url || "#", kind: "custom", description: "" });
        writeLocalPlans(plans);
        break;
      }
    }
  } else {
    await api(`/api/tasks/${taskId}/resources`, {
      method: "POST",
      body: JSON.stringify({ title, url, kind: "custom" }),
    });
  }
  await loadPlans();
});

detectBackend().then(loadPlans);
