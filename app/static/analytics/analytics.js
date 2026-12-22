(function () {
  "use strict";

  function initializeAnalytics() {
    const root = document.getElementById("uomsAnalytics");
    if (!root || root.dataset.initialized === "true") return;
    root.dataset.initialized = "true";

    const stateEl = root.querySelector("#analyticsState");
    const metricsEl = root.querySelector("#analyticsMetrics");
    const contentEl = root.querySelector("#analyticsContent");
    const domainsEl = root.querySelector("#analyticsDomains");
    const breadcrumbEl = root.querySelector("#analyticsBreadcrumb");
    const scopeEl = root.querySelector("#analyticsScope");
    const rangeEl = root.querySelector("#analyticsRange");
    const overviewUrl = root.dataset.overviewUrl;
    const moduleUrlBase = root.dataset.moduleUrlBase;
    const state = {
      moduleId: "",
      entityId: "",
      range: "30d",
      modules: [],
      singleDomain: false
    };

    function escapeHtml(value) {
      return String(value == null ? "" : value).replace(/[&<>"']/g, function (char) {
        return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char];
      });
    }

    function displayValue(metric) {
      if (metric.value === null || metric.value === undefined) return "—";
      const value = Number(metric.value);
      if (!Number.isFinite(value)) return "—";
      if (metric.format === "percent") return value.toLocaleString(undefined, { maximumFractionDigits: 1 }) + "%";
      if (metric.format === "amount") {
        const amount = value.toLocaleString(undefined, { maximumFractionDigits: 2 });
        return metric.currency ? amount + " " + metric.currency : amount;
      }
      return value.toLocaleString(undefined, { maximumFractionDigits: 1 });
    }

    function showState(message, isError) {
      stateEl.hidden = !message;
      stateEl.dataset.error = isError ? "true" : "false";
      stateEl.textContent = message || "";
    }

    function requestUrl(base, range) {
      return base + (base.includes("?") ? "&" : "?") + "range=" + encodeURIComponent(range);
    }

    async function fetchJSON(url) {
      const response = await fetch(url, { headers: { "Accept": "application/json" } });
      const responseText = await response.text();
      let data;
      try {
        data = responseText ? JSON.parse(responseText) : {};
      } catch (_) {
        const message = response.ok
          ? "Analytics returned an unreadable response. Please try again."
          : "Analytics could not be loaded (server error " + response.status + "). Please try again.";
        throw new Error(message);
      }
      if (!response.ok) {
        throw new Error(data.error || "Analytics could not be loaded (server error " + response.status + ").");
      }
      return data;
    }

    function renderMetrics(metrics) {
      metricsEl.innerHTML = (metrics || []).map(function (metric) {
        return '<article class="analytics-metric"><p class="analytics-metric-label">' +
          escapeHtml(metric.label) + '</p><p class="analytics-metric-value">' +
          escapeHtml(displayValue(metric)) + "</p>" +
          (metric.description ? '<p class="analytics-metric-description">' + escapeHtml(metric.description) + '</p>' : '') +
          "</article>";
      }).join("");
    }

    function renderDomainNavigation() {
      domainsEl.hidden = state.singleDomain;
      domainsEl.innerHTML = "";
      if (domainsEl.hidden) return;
      const label = document.createElement("label");
      label.className = "analytics-domain-select";
      label.textContent = "Business domain ";
      const select = document.createElement("select");
      select.setAttribute("aria-label", "Select analytics business domain");
      select.innerHTML = '<option value="">All modules</option>' + state.modules.map(function (module) {
        return '<option value="' + escapeHtml(module.id) + '">' + escapeHtml(module.name) + '</option>';
      }).join("");
      select.value = state.moduleId;
      select.addEventListener("change", function () {
        if (select.value) loadModule(select.value);
        else {
          state.moduleId = "";
          state.entityId = "";
          loadOverview();
        }
      });
      label.appendChild(select);
      domainsEl.appendChild(label);
    }

    function renderBreadcrumb(module, entity) {
      breadcrumbEl.innerHTML = "";
      const overview = document.createElement("button");
      overview.className = "analytics-nav-button";
      overview.type = "button";
      overview.textContent = root.dataset.orgName;
      overview.addEventListener("click", function () {
        if (state.singleDomain && module) {
          loadModule(module.id);
          return;
        }
        state.moduleId = "";
        state.entityId = "";
        loadOverview();
      });
      breadcrumbEl.appendChild(overview);
      if (module) {
        const current = document.createElement("span");
        current.className = "analytics-nav-button";
        current.setAttribute("aria-current", entity ? "false" : "page");
        current.textContent = module.name;
        if (entity) {
          current.setAttribute("role", "button");
          current.tabIndex = 0;
          current.addEventListener("click", function () { loadModule(module.id); });
          current.addEventListener("keydown", function (event) {
            if (event.key === "Enter" || event.key === " ") loadModule(module.id);
          });
        }
        breadcrumbEl.appendChild(current);
      }
      if (entity) {
        const item = document.createElement("span");
        item.className = "analytics-nav-button";
        item.setAttribute("aria-current", "page");
        item.textContent = entity.name;
        breadcrumbEl.appendChild(item);
      }
    }

    function renderOverview(data) {
      state.modules = data.modules || [];
      state.singleDomain = data.management_scope === "single_domain";
      renderDomainNavigation();
      renderBreadcrumb(null, null);
      scopeEl.textContent = state.singleDomain && state.modules[0]
        ? state.modules[0].name + " analytics"
        : "Organization overview";
      if (state.singleDomain && state.modules.length !== 1) {
        scopeEl.textContent = "Analytics configuration";
        renderMetrics([]);
        contentEl.innerHTML = '<div class="analytics-empty">A single-domain organization must have exactly one active module selected before analytics can open its domain view.</div>';
        return;
      }
      const analyticsCount = state.modules.filter(function (module) { return module.supported && !module.analytics_error; }).length;
      renderMetrics([
        { label: "Active business domains", value: state.modules.length, format: "count" },
        { label: "Domains with analytics", value: analyticsCount, format: "count" }
      ]);
      contentEl.innerHTML = '<section class="analytics-panel"><h2>Business domains</h2><div class="analytics-domain-grid" id="analyticsDomainCards"></div></section>';
      const grid = contentEl.querySelector("#analyticsDomainCards");
      if (!state.modules.length) {
        grid.innerHTML = '<div class="analytics-empty">No active business domains are registered for this organization.</div>';
        return;
      }
      grid.innerHTML = state.modules.map(function (module) {
        const summary = module.summary || [];
        const summaryText = summary.slice(0, 3).map(function (metric) {
          return escapeHtml(metric.label) + ": " + escapeHtml(displayValue(metric));
        }).join(" · ");
        return '<button class="analytics-domain-card" type="button" data-module-id="' +
          escapeHtml(module.id) + '"><h3>' + escapeHtml(module.name) + '</h3><div>' +
          (module.analytics_error ? escapeHtml(module.analytics_error) : module.supported ? (summaryText || "No analytical records for this period.") :
            "No domain analytics provider is available yet.") + '</div>' +
          (module.supported ? "" : '<div class="analytics-unsupported">Operational module data remains available in its workflow.</div>') +
          "</button>";
      }).join("");
      grid.querySelectorAll("[data-module-id]").forEach(function (button) {
        button.addEventListener("click", function () { loadModule(button.dataset.moduleId); });
      });
    }

    function renderTrend(trend) {
      if (!trend || !trend.labels || !trend.labels.length) return "";
      const expected = trend.expected || [];
      const depositsCollected = trend.deposits_collected || [];
      const max = Math.max.apply(null, expected.concat(trend.collected, depositsCollected, trend.expenses, [1]));
      return '<section class="analytics-panel"><h2>' +
        (expected.length ? "Lease obligations, receipts and expenses" : "Recorded expenses") +
        '</h2><div class="analytics-cashflow">' +
        trend.labels.map(function (label, index) {
          const obligations = Number(expected[index] || 0);
          const collected = Number(trend.collected[index] || 0);
          const depositReceipts = Number(depositsCollected[index] || 0);
          const expenses = Number(trend.expenses[index] || 0);
          return '<div class="analytics-cashflow-row"><span class="analytics-cashflow-date">' +
            escapeHtml(label) + '</span><div class="analytics-cashflow-bars">' +
            (expected.length ? '<div class="analytics-bar-line"><span class="analytics-bar-label">Obligations due</span><span class="analytics-bar-track"><span class="analytics-bar-fill expected" style="display:block;width:' +
            Math.max(0, obligations / max * 100) + '%"></span></span><span class="analytics-bar-value">' +
            escapeHtml(displayValue({ value: obligations, format: "amount" })) + '</span></div>' : '') +
            '<div class="analytics-bar-line"><span class="analytics-bar-label">Rent receipts</span><span class="analytics-bar-track"><span class="analytics-bar-fill" style="display:block;width:' +
            Math.max(0, collected / max * 100) + '%"></span></span><span class="analytics-bar-value">' +
            escapeHtml(displayValue({ value: collected, format: "amount" })) + '</span></div>' +
            '<div class="analytics-bar-line"><span class="analytics-bar-label">Deposit receipts</span><span class="analytics-bar-track"><span class="analytics-bar-fill deposits" style="display:block;width:' +
            Math.max(0, depositReceipts / max * 100) + '%"></span></span><span class="analytics-bar-value">' +
            escapeHtml(displayValue({ value: depositReceipts, format: "amount" })) + '</span></div>' +
            '<div class="analytics-bar-line"><span class="analytics-bar-label">Expenses</span><span class="analytics-bar-track"><span class="analytics-bar-fill expenses" style="display:block;width:' +
            Math.max(0, expenses / max * 100) + '%"></span></span><span class="analytics-bar-value">' +
            escapeHtml(displayValue({ value: expenses, format: "amount" })) + "</span></div></div></div>";
        }).join("") + "</div></section>";
    }

    function renderEntities(entities, module) {
      if (!entities || !entities.length) return "";
      const heading = module.domain === "property" ? "Property performance"
        : module.domain === "construction" ? "Project performance" : "Retail unit performance";
      return '<section class="analytics-panel"><h2>' +
        heading +
        '</h2><div class="analytics-entity-grid">' +
        entities.map(function (entity) {
          return '<button class="analytics-entity" type="button" data-entity-id="' +
            escapeHtml(entity.id) + '"><h3>' + escapeHtml(entity.name) +
            '</h3><p class="analytics-entity-status">' + escapeHtml(entity.status || "Current") +
            '</p><div class="analytics-entity-stats">' +
            (entity.metrics || []).map(function (metric) {
              return '<div class="analytics-entity-stat"><span>' + escapeHtml(metric.label) +
                '</span><strong>' + escapeHtml(displayValue(metric)) + '</strong>' +
                (metric.description ? '<small>' + escapeHtml(metric.description) + '</small>' : '') + '</div>';
            }).join("") + "</div></button>";
        }).join("") + "</div></section>";
    }

    function renderModule(data) {
      const module = data.module;
      renderDomainNavigation();
      renderBreadcrumb(module, null);
      scopeEl.textContent = module.name + " analytics";
      if (data.analytics_error) {
        renderMetrics([]);
        contentEl.innerHTML = '<div class="analytics-empty">' + escapeHtml(data.analytics_error) + '</div>';
        return;
      }
      if (!data.supported) {
        renderMetrics([]);
        contentEl.innerHTML = '<div class="analytics-empty">Analytical reporting is not yet available for this domain. Continue to use the domain’s operational workflows as usual.</div>';
        return;
      }
      renderMetrics(data.metrics);
      contentEl.innerHTML = (renderTrend(data.trend) || "") +
        renderEntities(data.entities, module) +
        ((!data.trend && !(data.entities || []).length) ? '<div class="analytics-empty">No analytical records are available for this period.</div>' : "");
      contentEl.querySelectorAll("[data-entity-id]").forEach(function (button) {
        button.addEventListener("click", function () { loadEntity(module.id, button.dataset.entityId); });
      });
    }

    function renderEntity(data) {
      const entity = data.entity;
      renderDomainNavigation();
      renderBreadcrumb(data.module, entity);
      scopeEl.textContent = data.module.name + " · " + entity.name;
      renderMetrics(data.metrics);
      const emptyMessage = data.module.domain === "retail"
        ? "Retail unit statistics are shown above."
        : "No date-based analytical series is available for this record.";
      contentEl.innerHTML = renderTrend(data.trend) ||
        '<div class="analytics-empty">' + escapeHtml(emptyMessage) + '</div>';
    }

    async function loadOverview() {
      state.entityId = "";
      showState("Loading organization analytics…", false);
      metricsEl.innerHTML = "";
      contentEl.innerHTML = "";
      try {
        const data = await fetchJSON(requestUrl(overviewUrl, state.range));
        renderOverview(data);
        showState("", false);
        if (state.singleDomain && state.modules.length === 1 && !state.moduleId) {
          loadModule(state.modules[0].id, false);
        }
      } catch (error) {
        showState(error.message + " ", true);
        const retry = document.createElement("button");
        retry.type = "button";
        retry.textContent = "Try again";
        retry.addEventListener("click", loadOverview);
        stateEl.appendChild(retry);
      }
    }

    async function loadModule(moduleId) {
      state.moduleId = String(moduleId);
      state.entityId = "";
      renderDomainNavigation();
      showState("Loading domain analytics…", false);
      metricsEl.innerHTML = "";
      contentEl.innerHTML = "";
      try {
        const data = await fetchJSON(requestUrl(moduleUrlBase + "/" + encodeURIComponent(moduleId), state.range));
        renderModule(data);
        showState("", false);
      } catch (error) {
        showState(error.message + " ", true);
        const retry = document.createElement("button");
        retry.type = "button";
        retry.textContent = "Try again";
        retry.addEventListener("click", function () { loadModule(moduleId); });
        stateEl.appendChild(retry);
      }
    }

    async function loadEntity(moduleId, entityId) {
      state.moduleId = String(moduleId);
      state.entityId = String(entityId);
      showState("Loading detailed analytics…", false);
      metricsEl.innerHTML = "";
      contentEl.innerHTML = "";
      try {
        const url = moduleUrlBase + "/" + encodeURIComponent(moduleId) +
          "/entities/" + encodeURIComponent(entityId);
        const data = await fetchJSON(requestUrl(url, state.range));
        renderEntity(data);
        showState("", false);
      } catch (error) {
        showState(error.message + " ", true);
        const retry = document.createElement("button");
        retry.type = "button";
        retry.textContent = "Try again";
        retry.addEventListener("click", function () { loadEntity(moduleId, entityId); });
        stateEl.appendChild(retry);
      }
    }

    rangeEl.addEventListener("change", function () {
      state.range = rangeEl.value;
      if (state.entityId) loadEntity(state.moduleId, state.entityId);
      else if (state.moduleId) loadModule(state.moduleId);
      else loadOverview();
    });

    window.UOMSAnalytics.currentRoot = root;
    loadOverview();
  }

  window.UOMSAnalytics = { initialize: initializeAnalytics, currentRoot: null };
  window.initializeAnalytics = initializeAnalytics;
})();
