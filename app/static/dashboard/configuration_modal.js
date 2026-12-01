/*
 * UOMS — module plan selection modal: loader + behaviour.
 *
 * Load ONCE with the dashboard (e.g. in the dashboard base template):
 *   <script defer src="{{ url_for('static', filename='dashboard/configuration_modal.js') }}"></script>
 *
 * Why this is a static file and not inline in configuration_modal.html:
 * <script> tags inside HTML inserted with insertAdjacentHTML never execute.
 * The server returns markup + scoped CSS + a JSON data island; this file
 * brings the behaviour and is called explicitly after insertion.
 *
 * It owns openModule(moduleName, moduleStatus). Configured modules open
 * directly; an unconfigured module first selects a subscription plan.
 *
 * The browser only displays plan data received from Flask. Flask validates
 * the selected plan and persists its subscription/trial details.
 */
(function () {
  "use strict";
  if (window.__uomsConfigModalLoaded) return;
  window.__uomsConfigModalLoaded = true;

  const ROOT_ID = "uomsPlanModal";
  const instances = new WeakMap(); // root element -> { controller, state, trigger, saving, closing }
  let scrollLocks = 0;
  let savedOverflow = "";
  let opening = false;

  // ------------------------------------------------------------------
  // Endpoints can be supplied by the dashboard template for deployments
  // mounted below a URL prefix.
  // ------------------------------------------------------------------
  function endpoints() {
    const o = window.UOMS_ENDPOINTS || {};
    return {
      configModal: o.configModal || "/billing/modal",
      selectPlan: o.selectPlan || "/billing/select-plan",
      homeContent: o.homeContent || "/dashboard/home-content",
    };
  }

  function requestHeaders() {
    const headers = { "Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest" };
    const csrf = document.querySelector('meta[name="csrf-token"]');
    if (csrf && csrf.content) headers["X-CSRFToken"] = csrf.content;
    return headers;
  }

  // ------------------------------------------------------------------
  // Small helpers
  // ------------------------------------------------------------------
  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") node.className = v;
      else node.setAttribute(k, v === true ? "" : String(v));
    }
    for (const c of children.flat()) {
      if (c == null || c === false) continue;
      node.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return node;
  }

  const nf = new Intl.NumberFormat("en-KE", { maximumFractionDigits: 2 });
  const fmt = (n) => nf.format(n);

  function lockScroll() {
    if (scrollLocks === 0) savedOverflow = document.documentElement.style.overflow;
    scrollLocks += 1;
    document.documentElement.style.overflow = "hidden";
  }
  function unlockScroll() {
    scrollLocks = Math.max(0, scrollLocks - 1);
    if (scrollLocks === 0) document.documentElement.style.overflow = savedOverflow;
  }

  function andList(parts) {
    if (parts.length <= 1) return parts.join("");
    return parts.slice(0, -1).join(", ") + " and " + parts[parts.length - 1];
  }

  // ------------------------------------------------------------------
  // Pure recommendation logic (data-driven: only uses the payload's limits)
  // ------------------------------------------------------------------
  function evaluateRequirements(data, requirements) {
    const byPlan = {};
    data.plan_order.forEach((tier) => {
      const limits = data.limits_by_plan[tier];
      byPlan[tier] = data.metrics
        .filter((m) => m.key in requirements && m.key in limits && requirements[m.key] > limits[m.key])
        .map((m) => ({ metric: m.key, value: requirements[m.key], limit: limits[m.key] }));
    });
    const recommended = data.plan_order.find((t) => byPlan[t].length === 0) || null;
    return { byPlan, recommended };
  }

  function metricByKey(data, key) { return data.metrics.find((m) => m.key === key); }
  function planByKey(data, key) { return data.plans.find((p) => p.key === key); }
  function count(metric, n) { return fmt(n) + " " + (n === 1 ? metric.unit : metric.unit_plural); }

  function buildRecommendation(data, evaluation, requirements) {
    const names = Object.fromEntries(data.plans.map((p) => [p.key, p.name]));
    const order = data.plan_order;
    const last = order[order.length - 1];

    if (Object.keys(requirements).length === 0) {
      return { kind: "neutral", recommended: null, title: "Enter your expected numbers",
               body: "Fill in the fields above and we'll recommend the lowest plan that covers them." };
    }

    if (evaluation.recommended === null) {
      const clauses = evaluation.byPlan[last].map((e) => {
        const m = metricByKey(data, e.metric);
        return "your expected " + m.noun + " (" + fmt(e.value) + ") is above the " + names[last] + " limit of " + fmt(e.limit);
      });
      return { kind: "over", recommended: null, title: "Your needs exceed every plan",
               body: "Your requirements are beyond what any plan covers: " + andList(clauses) + ". " +
                     names[last] + " is the highest plan and doesn't offer unlimited capacity, so contact UOMS about a custom arrangement before choosing." };
    }

    const idx = order.indexOf(evaluation.recommended);
    const rec = evaluation.recommended;
    const stated = Object.keys(requirements).map((k) => metricByKey(data, k)).filter((m) => m && m.ask === "primary");

    if (idx === 0) {
      const within = stated.map((m) => "up to " + count(m, data.limits_by_plan[rec][m.key]));
      return { kind: "ok", recommended: rec, title: names[rec] + " fits your needs",
               body: "Everything you entered is within the " + names[rec] + " limits" +
                     (within.length ? " (" + andList(within) + ")" : "") + ". You don't need to pay for more capacity." };
    }

    const prev = order[idx - 1];
    const exceeded = evaluation.byPlan[prev];
    const reasons = exceeded.map((e) => {
      const m = metricByKey(data, e.metric);
      return "your expected " + m.noun + " (" + fmt(e.value) + ") exceeds the " + names[prev] + " limit of " + fmt(e.limit);
    });
    const nowCovers = exceeded.map((e) => "up to " + count(metricByKey(data, e.metric), data.limits_by_plan[rec][e.metric]));
    const tail = rec === last
      ? names[rec] + " is the highest plan and covers everything you entered."
      : "It gives you the capacity you need without requiring you to pay for the " + names[last] + " plan.";
    return { kind: "upgrade", recommended: rec, title: names[rec] + " is recommended",
             body: names[rec] + " is recommended because " + andList(reasons) + ". " +
                   names[rec] + " supports " + andList(nowCovers) + ". " + tail };
  }

  // ------------------------------------------------------------------
  // Loader — opens configured modules directly and requests first access otherwise.
  // ------------------------------------------------------------------
  async function openModule(moduleName, moduleStatus, moduleCode, managePlan, organizationPlan) {
    if (opening) return;
    const main = document.getElementById("mainContent");
    const name = moduleName || (!organizationPlan && main && main.dataset.moduleName) || "";
    const sameModule = !organizationPlan && main && (!moduleName || moduleName === main.dataset.moduleName);
    const code = moduleCode || (sameModule ? (main.dataset.moduleCode || "") : "");
    if (!name && !code && !organizationPlan) { console.warn("openModule: no module supplied."); return; }

    const status = String(moduleStatus || (sameModule && main.dataset.moduleStatus) || "").trim().toLowerCase();
    if (main && name && status === "configured") {
      main.dataset.moduleName = name;
      main.dataset.moduleCode = code || name;
      main.dataset.moduleStatus = "Configured";
    }
    if (status === "maintenance") {
      showLoadError(name + " is currently under maintenance.");
      return;
    }
    if (status === "configured" && !managePlan) {
      if (typeof window.openConfiguredModule !== "function") {
        console.error("openModule: configured-module loader is unavailable.");
        showLoadError("We couldn't open this module. Please reload the dashboard and try again.");
        return;
      }
      await window.openConfiguredModule(code || name);
      return;
    }

    opening = true;
    const trigger = document.activeElement;
    try {
      closeConfigurationModal({ immediate: true });
      const res = await fetch(endpoints().configModal, {
        method: "POST", headers: requestHeaders(), credentials: "same-origin",
        body: JSON.stringify({
          moduleName: name,
          moduleCode: code || undefined,
          managePlan: !!managePlan,
          organizationPlan: !!organizationPlan,
        }),
      });
      if (!res.ok) throw new Error("HTTP " + res.status);
      document.body.insertAdjacentHTML("beforeend", await res.text());

      const root = document.getElementById(ROOT_ID);
      if (!root) throw new Error("Workspace billing modal markup is missing from the response.");
      initializeConfigurationModal(root);
      showModal(root, trigger);
    } catch (err) {
      console.error("openModule failed:", err);
      showLoadError("We couldn't open workspace billing. Please try again.");
    } finally {
      opening = false;
    }
  }

  function showLoadError(message) {
    const note = el("div", { role: "alert" }, message);
    note.style.cssText = "position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:2100;" +
      "background:#b42318;color:#fff;padding:10px 16px;border-radius:10px;font:14px/1.4 system-ui,sans-serif;";
    document.body.append(note);
    setTimeout(() => note.remove(), 4000);
  }

  function showModal(root, trigger) {
    const inst = instances.get(root);
    if (inst) inst.trigger = trigger;
    root.hidden = false;
    lockScroll();
    inst && (inst.scrollLocked = true);
    requestAnimationFrame(() => root.classList.add("is-open"));
    const dialog = root.querySelector(".uomsplan__dialog");
    if (dialog) dialog.focus();
  }

  function closeConfigurationModal(opts) {
    const root = document.getElementById(ROOT_ID);
    if (!root) return;
    const inst = instances.get(root);
    if (inst && inst.closing) return;
    if (inst && inst.saving && !(opts && opts.force)) return;
    if (inst) {
      inst.closing = true;
      inst.controller.abort(); // removes every listener registered with its signal
    }
    if (root.contains(document.activeElement)) document.activeElement.blur();
    if (inst && inst.scrollLocked) { unlockScroll(); inst.scrollLocked = false; }
    root.classList.remove("is-open");

    const finish = () => {
      root.remove();
      if (inst && inst.trigger && document.contains(inst.trigger) && typeof inst.trigger.focus === "function") {
        inst.trigger.focus();
      }
    };
    const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if ((opts && opts.immediate) || reduced) finish(); else setTimeout(finish, 200);
  }

  // ------------------------------------------------------------------
  // Initializer — safe to call more than once for the same modal
  // ------------------------------------------------------------------
  function initializeConfigurationModal(rootArg) {
    const root = rootArg || document.getElementById(ROOT_ID);
    if (!root || root.dataset.initialized === "true") return;
    root.dataset.initialized = "true";

    const controller = new AbortController();
    const signal = controller.signal;
    const inst = { controller, trigger: null, saving: false, closing: false, scrollLocked: false };
    instances.set(root, inst);

    const dataNode = root.querySelector("#uomsPlanData");
    let data;
    try { data = JSON.parse(dataNode.textContent); } catch (e) { console.error("Plan data unreadable.", e); return; }
    const fixedTiers = data.catalog_mode === "fixed_tiers";
    if (fixedTiers) {
      root.classList.add("uomsplan--fixed-tiers");
      root.querySelector(".uomsplan__req").hidden = true;
      root.querySelector('[data-region="recommendation"]').hidden = true;
    }

    // Close handling works in every state (available / unavailable / unsupported).
    root.addEventListener("click", (e) => {
      if (e.target.closest("[data-plan-close]")) closeConfigurationModal();
    }, { signal });
    root.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.stopPropagation(); closeConfigurationModal(); return; }
      if (e.key === "Tab") trapFocus(root, e);
    }, { signal });

    if (data.state !== "available") return;

    const q = (name) => root.querySelector('[data-region="' + name + '"]');
    const state = {
      interval: data.billing.default,
      selected: data.current_subscription ? data.current_subscription.plan : null,
      inputs: {},
      evaluation: null,
      recommendation: null,
    };
    if (data.current_subscription && data.current_subscription.billing_interval) {
      state.interval = data.current_subscription.billing_interval;
    }
    data.metrics.forEach((m) => {
      const used = data.usage[m.key];
      const start = m.default != null ? Math.max(m.default, used || 0) : (used || null);
      state.inputs[m.key] = start == null ? "" : String(start);
    });

    // ---- requirements ----
    function effectiveRequirements() {
      const out = {};
      data.metrics.forEach((m) => {
        const raw = state.inputs[m.key];
        let n = null;
        if (raw !== "" && raw != null) {
          const parsed = Number(raw);
          if (Number.isFinite(parsed) && parsed >= 0) n = Math.floor(parsed);
        }
        const used = data.usage[m.key];
        // Current usage is a floor for capacity metrics: you can't plan for less than you hold.
        if (m.kind === "capacity" && used) n = Math.max(n == null ? 0 : n, used);
        if (n != null) out[m.key] = n;
      });
      return out;
    }

    function renderFields() {
      const primary = q("fields"), more = q("more-fields");
      primary.replaceChildren(); more.replaceChildren();
      let advancedCount = 0;
      data.metrics.filter((m) => m.ask).forEach((m) => {
        const id = "uomsPlanField-" + m.key;
        const used = data.usage[m.key];
        const help = [m.help, used ? "You currently have " + count(m, used) + "." : ""].filter(Boolean).join(" ");
        const input = el("input", { type: "number", id, min: m.min, max: m.max, step: 1, inputmode: "numeric",
                                    value: state.inputs[m.key], "data-metric": m.key, "aria-describedby": id + "-help" });
        const field = el("div", { class: "uomsplan__field" }, el("label", { for: id }, m.label), input,
                         el("small", { id: id + "-help" }, help));
        if (m.ask === "primary") primary.append(field); else { more.append(field); advancedCount += 1; }
      });
      q("more").hidden = advancedCount === 0;
    }

    root.addEventListener("input", (e) => {
      const input = e.target.closest("input[data-metric]");
      if (!input) return;
      state.inputs[input.dataset.metric] = input.value;
      recompute();
    }, { signal });

    // ---- billing toggle ----
    function renderBilling() {
      const box = q("billing");
      box.querySelectorAll(".uomsplan__seg").forEach((n) => n.remove());
      const seg = el("div", { class: "uomsplan__seg" });
      data.billing.intervals.forEach((iv) => {
        const id = "uomsPlanBilling-" + iv.key;
        const radio = el("input", { type: "radio", name: "uomsPlanBilling", id, value: iv.key, checked: state.interval === iv.key });
        const label = el("label", { for: id, class: state.interval === iv.key ? "is-active" : "" }, radio, iv.label,
          iv.discount_percent ? el("span", { class: "uomsplan__save" }, "Save " + iv.discount_percent + "%") : null);
        seg.append(label);
      });
      box.append(seg);
    }
    root.addEventListener("change", (e) => {
      if (e.target.name !== "uomsPlanBilling") return;
      state.interval = e.target.value;
      renderBilling(); renderPlans(); renderSummary();
    }, { signal });

    // ---- plans ----
    function renderPlans() {
      const wrap = q("plans");
      wrap.replaceChildren();
      data.plans.forEach((plan, i) => {
        const price = plan.prices[state.interval];
        const exceeded = state.evaluation.byPlan[plan.key];
        const isRec = !fixedTiers && state.recommendation.recommended === plan.key;
        const isSel = state.selected === plan.key;
        const isCurrent = data.current_subscription && !data.pricing_changed &&
          data.current_subscription.plan === plan.key &&
          data.current_subscription.management_scope === data.organization.management_scope;
        const prev = i > 0 ? data.plans[i - 1] : null;
        const nameId = "uomsPlanName-" + plan.key;

        const badges = el("div", { class: "uomsplan__badges" },
          isRec ? el("span", { class: "uomsplan__badge uomsplan__badge--rec" }, "Recommended") : null,
          isCurrent ? el("span", { class: "uomsplan__badge" }, "Current plan") : null,
          isSel ? el("span", { class: "uomsplan__badge uomsplan__badge--sel" }, "Selected") : null);

        const yearly = state.interval !== "monthly";
        const billed = el("p", { class: "uomsplan__billed" },
          yearly ? data.currency.symbol + " " + fmt(price.total) + " billed yearly" : "Billed monthly");
        if (yearly && price.savings_percent) {
          billed.append(el("span", { class: "uomsplan__save" }, "Save " + price.savings_percent + "%"));
        }

        const limits = plan.limits.length
          ? el("dl", { class: "uomsplan__limits" },
              plan.limits.map((l) => {
                const current = data.usage && data.usage[l.key];
                const usageText = current != null
                  ? "Current: " + fmt(current)
                  : (l.key === "messages_per_month" ? "Usage tracking not connected yet" : null);
                return el("div", null, el("dt", null, l.label),
                  el("dd", null, "Up to " + (l.value == null ? "Unlimited" : fmt(l.value)),
                    usageText ? el("small", null, usageText) : null));
              })
            )
          : null;

        const features = el("ul", { class: "uomsplan__features" }, plan.features.map((f) => el("li", null, f)));
        const moduleCharge = el("p", { class: "uomsplan__headline" },
          "Fixed workspace rate. Optional module access is billed separately for the uncovered time in the workspace period.");

        const fit = exceeded.length
          ? el("ul", { class: "uomsplan__fit" }, exceeded.map((e) => {
              const m = metricByKey(data, e.metric);
              return el("li", null, "Your expected " + m.noun + " (" + fmt(e.value) + ") is above this plan's limit of " + fmt(e.limit) + ".");
            }))
          : null;

        const btn = el("button", { type: "button", "data-plan": plan.key, "aria-pressed": String(isSel),
          class: "uomsplan__pick" + (isRec ? " uomsplan__pick--rec" : "") }, isSel ? "Selected" : "Select " + plan.name);

        wrap.append(el("article", { role: "listitem", "aria-labelledby": nameId,
            class: "uomsplan__card" + (isRec ? " is-recommended" : "") + (isSel ? " is-selected" : "") },
          badges,
          el("h3", { id: nameId }, plan.name),
          el("p", { class: "uomsplan__tagline" }, plan.tagline),
          el("div", { class: "uomsplan__price" },
            el("span", { class: "uomsplan__amount" },
              data.currency.symbol + " " + fmt(price.per_month)),
            el("span", { class: "uomsplan__per" }, "/month")),
          billed,
          moduleCharge,
          limits,
          prev && plan.includes_previous ? el("p", { class: "uomsplan__lead" }, "Everything in " + prev.name + ", plus:") : null,
          features, fit, btn));
      });
    }

    q("plans").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-plan]");
      if (!btn || inst.saving) return;
      state.selected = btn.dataset.plan; // choosing is explicit; nothing is auto-selected
      renderPlans(); renderSummary();
    }, { signal });

    // ---- recommendation + footer ----
    function renderRecommendation() {
      const box = q("recommendation");
      box.dataset.kind = state.recommendation.kind;
      box.replaceChildren(el("h3", null, state.recommendation.title), el("p", null, state.recommendation.body));
    }

    function renderFootnote() {
      const parts = [];
      if (data.metrics.some((m) => m.key === "stk_push_requests")) {
        parts.push("STK Push allowances count payment requests you initiate each month; the confirmation of a request isn't counted again.");
      }
      if (data.notices.enforcement) parts.push(data.notices.enforcement);
      q("footnote").textContent = parts.join(" ");
    }

    function renderSummary() {
      const summary = q("summary"), confirm = q("confirm");
      summary.replaceChildren();
      if (!state.selected) {
        summary.append("Select a plan to continue.");
        confirm.disabled = true;
        confirm.textContent = data.is_plan_change ? "Request plan change" : "Start free month";
        return;
      }
      const plan = planByKey(data, state.selected);
      const price = plan.prices[state.interval];
      const ivLabel = data.billing.intervals.find((i) => i.key === state.interval).label;
      const workspaceChanged = data.current_subscription && data.pricing_changed;
      summary.append(
        el("strong", null, plan.name + " · " + ivLabel),
        data.is_plan_change
          ? " — plan changes are applied after payment is confirmed."
          : " — free trial, then " + data.currency.symbol + " " + fmt(price.total) +
            (state.interval === "monthly" ? " per month." : " per year.")
      );
      if (workspaceChanged) {
        summary.append(el("span", { class: "uomsplan__warn" },
          "Plan details were refreshed for this workspace."));
      }
      state.evaluation.byPlan[plan.key].forEach((e) => {
        const m = metricByKey(data, e.metric);
        summary.append(el("span", { class: "uomsplan__warn" },
          plan.name + " allows up to " + count(m, e.limit) + "; you expect " + fmt(e.value) + "."));
      });
      summary.append(el("span", { class: "uomsplan__warn", style: "color:#5b6b86" }, data.notices.confirm));
      const same = data.current_subscription &&
        !data.pricing_changed &&
        data.current_subscription.status !== "payment_required" &&
        data.current_subscription.plan === state.selected &&
        data.current_subscription.billing_interval === state.interval &&
        data.current_subscription.management_scope === data.organization.management_scope;
      confirm.disabled = !!same || inst.saving;
      confirm.textContent = same ? "Current plan" :
        (data.current_subscription && data.current_subscription.status === "payment_required"
          ? "Request renewal"
          : (data.is_plan_change ? "Request plan change" : "Start free month"));
    }

    function recompute() {
      const req = effectiveRequirements();
      state.evaluation = evaluateRequirements(data, req);
      state.recommendation = buildRecommendation(data, state.evaluation, req);
      renderRecommendation(); renderPlans(); renderSummary();
    }

    // ---- save ----
    function showAlert(message, list) {
      const body = q("body");
      body.querySelectorAll(".uomsplan__alert").forEach((n) => n.remove());
      const box = el("div", { class: "uomsplan__alert", role: "alert" }, message);
      if (list && list.length) box.append(el("ul", null, list.map((t) => el("li", null, t))));
      body.prepend(box);
      body.scrollTop = 0;
    }

    q("confirm").addEventListener("click", async () => {
      if (inst.saving || !state.selected) return;
      inst.saving = true;
      const confirm = q("confirm");
      confirm.disabled = true; confirm.textContent = "Saving…";
      root.querySelectorAll(".uomsplan__alert").forEach((n) => n.remove());
      try {
        const res = await fetch(endpoints().selectPlan, {
          method: "POST", headers: requestHeaders(), credentials: "same-origin",
          body: JSON.stringify({
            moduleKey: data.module.key,
            targetModuleName: data.target_module_name,
            plan: state.selected,
            billingInterval: state.interval,
            requirements: {},
          }),
        });
        let json = null;
        try { json = await res.json(); } catch (_) { /* non-JSON error page */ }
        if (!res.ok || !json || json.status !== "success") {
          showAlert((json && json.message) || "We couldn't save your plan. Please try again.", json && json.errors);
        } else {
          showResult(json);
        }
      } catch (err) {
        showAlert("We couldn't reach UOMS. Check your connection and try again.");
      } finally {
        inst.saving = false;
        if (!q("result").hidden) return;
        renderSummary();
      }
    }, { signal });

    function showResult(json) {
      q("body").hidden = true; q("footer").hidden = true;
      const box = q("result");
      box.hidden = false;
      const warnings = (json.data && json.data.warnings) || [];
      box.replaceChildren(
        el("div", { class: "uomsplan__tick", "aria-hidden": "true" }, "✓"),
        el("h3", null, json.data && json.data.first_access ? "Your free month has started" : "Plan change request saved"),
        el("p", null, json.message || "Your selection has been saved."),
        warnings.map((w) => el("p", null, w)),
        el("div", { class: "uomsplan__actions", style: "justify-content:center;margin-top:18px" },
          el("button", { type: "button", class: "uomsplan__btn uomsplan__btn--primary", "data-plan-close": "" }, "Done")));
      // Let the dashboard react (e.g. refresh its initial view). No page navigation here.
      document.dispatchEvent(new CustomEvent("uoms:subscription-plan-selected",
        { detail: { module: data.module, plan: state.selected, billingInterval: state.interval, response: json.data || null } }));
      const done = box.querySelector("button");
      if (done) {
        done.addEventListener("click", async () => {
          const saved = json.data || {};
          if (!saved.first_access) return;

          if (data.module.key === "organization" || saved.management_scope === "multi_domain") {
            closeConfigurationModal({ immediate: true });
            if (typeof window.loadDashboardHome === "function") {
              await window.loadDashboardHome();
            } else {
              console.error("The dashboard home loader is unavailable after workspace activation.");
            }
            return;
          }
          if (!saved.open_module) return;

          const main = document.getElementById("mainContent");
          if (main) {
            main.dataset.moduleName = saved.module_name || data.module.display_name;
            main.dataset.moduleCode = saved.module_code || data.module.key;
            main.dataset.moduleStatus = saved.configuration_status || "Configured";
            main.dataset.initialView = "module";
          }

          closeConfigurationModal({ immediate: true });
          if (typeof window.openConfiguredModule === "function") {
            window.openConfiguredModule(saved.module_code || data.module.key);
          } else {
            console.error("The configured-module loader is unavailable after activation.");
          }
        }, { once: true, signal });
        done.focus();
      }
    }

    renderBilling();
    renderFields();
    recompute();
    renderFootnote();
  }

  function trapFocus(root, e) {
    const dialog = root.querySelector(".uomsplan__dialog");
    const nodes = Array.from(dialog.querySelectorAll(
      'a[href],button:not([disabled]),input:not([disabled]),select,textarea,summary,[tabindex]:not([tabindex="-1"])'))
      .filter((n) => !n.closest("[hidden]"));
    if (!nodes.length) { e.preventDefault(); dialog.focus(); return; }
    const first = nodes[0], last = nodes[nodes.length - 1];
    if (e.shiftKey && (document.activeElement === first || document.activeElement === dialog)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }

  // Deliberate globals: the loader the dashboard already calls, the
  // initializer, and a close helper. Pure helpers hang off the initializer
  // (used by tests; harmless otherwise).
  initializeConfigurationModal.helpers = { evaluateRequirements, buildRecommendation };
  window.openModule = openModule;
  window.openOrganizationBilling = (targetModuleName) =>
    openModule(targetModuleName || "", targetModuleName ? "Not Configured" : "Configured",
      null, !targetModuleName, true);
  window.openModulePlan = (moduleName) => window.openOrganizationBilling(moduleName);
  window.openCurrentModulePlan = () => window.openOrganizationBilling();
  window.initializeConfigurationModal = initializeConfigurationModal;
  window.closeConfigurationModal = closeConfigurationModal;
})();
