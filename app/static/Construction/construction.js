/* =========================================================================
   Construction Module — Behavior
   Exposes window.initializeConstruction(), safe to call repeatedly (e.g.
   every time the section is re-injected into #mainContent). Scoped to the
   nearest [data-module="construction"] root — never touches document-wide
   listeners except one delegated document click (for closing menus/modals),
   which is itself guarded against being attached twice.
   ========================================================================= */

(function () {
  "use strict";

  var API_BASE = "/construction/api";
  var initialized = false; // guards the one document-level listener
  var currentRoot = null;

  // -----------------------------------------------------------------------
  // Entry point
  // -----------------------------------------------------------------------
  function initializeConstruction(root) {
    root = root || document.getElementById("construction-module");
    if (!root) return;

    // Re-running init on the same root should not double-bind its own
    // listeners either, in case another part of the app calls this twice
    // without re-injecting the markup.
    if (root.dataset.conInitialized === "true") {
      currentRoot = root;
      applyPermissionVisibility(root);
      if (window.initializeConstructionProcurement) window.initializeConstructionProcurement();
      return;
    }
    root.dataset.conInitialized = "true";
    currentRoot = root;
    var paymentNotice = window.sessionStorage.getItem("constructionPaymentNotice");
    if (paymentNotice) {
      window.sessionStorage.removeItem("constructionPaymentNotice");
      showToast(root, paymentNotice);
    }

    bindHeaderActions(root);
    bindWorkforceView(root);
    bindSiteSectionNavigation(root);
    bindProjectOverviewEditor(root);
    bindSiteConfiguration(root);
    bindSiteRecordActions(root);
    bindResourceWorkspace(root);
    bindPlanningWorkspace(root);
    bindTileNav(root);
    bindProjectFilters(root);
    //bindSiteSectionNav(root);
    bindSiteCards(root);
    bindModals(root);
    bindAddSiteForm(root);
    bindUploadZones(root);
    bindStandaloneUploadForm(root);
    applyPermissionVisibility(root);
    // Procurement is a separate IIFE and the construction page is injected
    // after DOMContentLoaded. Explicitly boot it after its fragment exists.
    if (window.initializeConstructionProcurement) window.initializeConstructionProcurement();

    if (!initialized) {
      // One delegated, document-level listener for closing open menus when
      // clicking outside them. Guarded so a second initializeConstruction()
      // call (possibly on a different root, after re-injection) never adds
      // a second copy.
      document.addEventListener("click", handleDocumentClick);
      document.addEventListener("keydown", handleDocumentKeydown);
      initialized = true;
    }
  }

  function bindResourceWorkspace(root) {
    var siteId = root.dataset.siteId;
    var panel = root.querySelector('[data-panel="resources"]');
    if (!siteId || !panel || panel.dataset.resourcesBound === "true") return;
    panel.dataset.resourcesBound = "true";
    // Site Management can open the request form while the Resources panel is
    // hidden. A modal dialog must not remain under that hidden ancestor or it
    // can make the visible page inert without showing the dialog.
    var requestDialog = panel.querySelector("[data-resource-request-dialog]");
    if (requestDialog) root.appendChild(requestDialog);
    var pickerDialog = panel.querySelector("[data-resource-picker-dialog]");
    if (pickerDialog) root.appendChild(pickerDialog);
    var resourceDialogs = Array.prototype.slice.call(root.querySelectorAll(".con-resource-dialog"));
    var openResourceDialogs = [];
    var resourceModalState = null;
    var state = { data: null, page: "overview", activeRequestLine: null, activePickerSelection: null };
    var esc = function (value) { return String(value == null ? "" : value).replace(/[&<>\"']/g, function (c) { return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" })[c]; }); };
    var resourceUrl = "/sites/" + encodeURIComponent(siteId) + "/resources";
    function resourceCall(path, method, body) {
      var options = { method: method || "GET", headers: { Accept: "application/json" } };
      if (body) { options.headers["Content-Type"] = "application/json"; options.body = JSON.stringify(body); }
      return fetch(API_BASE + path, options).then(function (response) { return response.json().catch(function () { return {}; }).then(function (result) {
        if (!response.ok) throw new Error(typeof result.error === "string" ? result.error : (result.error && result.error.message) || "The resource request failed.");
        return result.data || result;
      }); });
    }
    function showWithinMainContent(dialog) {
      var main = document.getElementById("mainContent");
      if (!main) throw new Error("The main content area is unavailable.");
      if (dialog.open) dialog.close();
      if (!resourceModalState) {
        resourceModalState = { main: main, overflow: main.style.overflow, scrollTop: main.scrollTop };
        main.classList.add("con-resource-modal-open");
        main.style.overflow = "hidden";
      }

      var scrim = document.createElement("div");
      scrim.className = "con-resource-modal-scrim";
      scrim.setAttribute("aria-hidden", "true");
      dialog.parentNode.insertBefore(scrim, dialog);
      var modalEntry = { scrim: scrim };
      dialog._resourceModalEntry = modalEntry;
      dialog._resourceReturnFocus = document.activeElement;
      openResourceDialogs.push(modalEntry);
      scrim.addEventListener("click", function () { dialog.close(); });
      scrim.addEventListener("wheel", function (event) { event.preventDefault(); }, { passive: false });
      scrim.addEventListener("touchmove", function (event) { event.preventDefault(); }, { passive: false });

      function positionModal() {
        var rect = main.getBoundingClientRect();
        var left = Math.max(0, rect.left);
        var right = Math.min(window.innerWidth, rect.right);
        var top = Math.max(0, rect.top);
        var topbar = document.querySelector(".topbar");
        if (topbar) {
          var topbarRect = topbar.getBoundingClientRect();
          if (topbarRect.bottom > 0 && topbarRect.top < window.innerHeight) {
            top = Math.max(top, Math.min(window.innerHeight, topbarRect.bottom));
          }
        }
        var bottom = Math.min(window.innerHeight, rect.bottom);
        var width = Math.max(0, right - left);
        var height = Math.max(0, bottom - top);
        var centerX = left + width / 2;
        var centerY = top + height / 2;
        var layer = 1100 + (openResourceDialogs.indexOf(modalEntry) * 2);
        scrim.style.left = left + "px";
        scrim.style.top = top + "px";
        scrim.style.width = width + "px";
        scrim.style.height = height + "px";
        scrim.style.zIndex = String(layer);
        dialog.style.left = centerX + "px";
        dialog.style.top = centerY + "px";
        dialog.style.width = Math.max(0, Math.min(760, width - 24)) + "px";
        dialog.style.maxWidth = Math.max(0, width - 24) + "px";
        dialog.style.maxHeight = Math.max(0, height - 24) + "px";
        dialog.style.zIndex = String(layer + 1);
      }
      modalEntry.position = positionModal;
      modalEntry.onWindowChange = positionModal;
      window.addEventListener("resize", modalEntry.onWindowChange);
      window.addEventListener("scroll", modalEntry.onWindowChange, true);
      positionModal();
      dialog.setAttribute("aria-modal", "true");
      try {
        dialog.setAttribute("open", "");
      } catch (error) {
        closeWithinMainContent(dialog);
        throw error;
      }
      var firstField = dialog.querySelector("input:not([type='hidden']):not([disabled]), select:not([disabled]), textarea:not([disabled]), button:not([disabled])");
      (firstField || dialog).focus();
    }
    function closeWithinMainContent(dialog) {
      var entry = dialog && dialog._resourceModalEntry;
      if (!entry) return;
      var returnFocus = dialog._resourceReturnFocus;
      window.removeEventListener("resize", entry.onWindowChange);
      window.removeEventListener("scroll", entry.onWindowChange, true);
      entry.scrim.remove();
      openResourceDialogs = openResourceDialogs.filter(function (item) { return item !== entry; });
      dialog._resourceModalEntry = null;
      dialog._resourceReturnFocus = null;
      dialog.removeAttribute("aria-modal");
      if (resourceModalState && !openResourceDialogs.length) {
        var saved = resourceModalState;
        resourceModalState = null;
        saved.main.classList.remove("con-resource-modal-open");
        saved.main.style.overflow = saved.overflow;
        saved.main.scrollTop = saved.scrollTop;
      } else {
        openResourceDialogs.forEach(function (item) { item.position(); });
      }
      if (returnFocus && returnFocus.isConnected && !dialog.open) returnFocus.focus();
    }
    resourceDialogs.forEach(function (dialog) {
      dialog.addEventListener("close", function () { closeWithinMainContent(dialog); });
      dialog.addEventListener("keydown", function (event) {
        if (event.key === "Escape") {
          event.preventDefault();
          dialog.close();
          return;
        }
        if (event.key !== "Tab") return;
        var focusable = Array.prototype.filter.call(dialog.querySelectorAll('button:not([disabled]),input:not([disabled]):not([type="hidden"]),select:not([disabled]),textarea:not([disabled]),[href],[tabindex]:not([tabindex="-1"])'), function (element) {
          return !element.hidden && element.getClientRects().length > 0;
        });
        if (!focusable.length) return;
        if (event.shiftKey && document.activeElement === focusable[0]) {
          event.preventDefault();
          focusable[focusable.length - 1].focus();
        } else if (!event.shiftKey && document.activeElement === focusable[focusable.length - 1]) {
          event.preventDefault();
          focusable[0].focus();
        }
      });
    });
    function alertFor(selector, message) { var box = panel.querySelector(selector); if (box) { box.textContent = message || ""; box.hidden = !message; } }
    function setPage(page) {
      state.page = page;
      panel.querySelectorAll("[data-resource-page]").forEach(function (node) { node.hidden = node.dataset.resourcePage !== page; });
      var landing = panel.querySelector("[data-resource-landing]"); if (landing) landing.hidden = page !== "overview";
      if (page === "materials") renderMaterials();
      if (page === "equipment") renderEquipment();
      if (page === "requests") renderRequests();
    }
    function refresh() {
      var status = panel.querySelector("[data-resource-status]"); if (status) { status.textContent = "Loading site resources…"; status.hidden = false; }
      return resourceCall(resourceUrl, "GET").then(function (data) { state.data = data; if (status) status.hidden = true; renderSummary(); setPage(state.page); return data; });
    }
    function renderSummary() {
      var data = state.data || {};
      var values = { people: (data.employees || []).length, materials: (data.materials || []).filter(function (x) { return x.stock > 0; }).length,
        equipment: (data.equipment || []).length, suppliers: (data.suppliers || []).length, requests: (data.requests || []).length };
      Object.keys(values).forEach(function (key) { var node = panel.querySelector('[data-resource-count="' + key + '"]'); if (node) node.textContent = String(values[key]); });
      var can = data.permissions || {};
      var addMaterial = panel.querySelector("[data-resource-add-material]"); if (addMaterial) addMaterial.hidden = !can.register;
      var addEquipment = panel.querySelector("[data-resource-add-equipment]"); if (addEquipment) addEquipment.hidden = !can.equipment;
      panel.querySelectorAll("[data-resource-open='requests']").forEach(function (button) { button.hidden = !can.request; button.disabled = !can.request; });
      panel.querySelectorAll("[data-resource-navigate='suppliers']").forEach(function (button) { button.hidden = !can.suppliers; button.disabled = !can.suppliers; });
      panel.querySelectorAll("[data-resource-open='equipment']").forEach(function (button) { var allowed = !!(can.equipment_view || can.equipment); button.hidden = !allowed; button.disabled = !allowed; });
      panel.querySelectorAll("[data-resource-open='materials']").forEach(function (button) { button.hidden = !can.material_view; button.disabled = !can.material_view; });
      panel.querySelectorAll("[data-resource-open='people']").forEach(function (button) { button.hidden = !can.people; button.disabled = !can.people; });
      var planRequestButton = root.querySelector("[data-open-resource-request]"); if (planRequestButton) planRequestButton.hidden = !can.request;
    }
    function renderMaterials() {
      var target = panel.querySelector("[data-resource-material-list]"); if (!target) return;
      var materials = (state.data.materials || []);
      target.innerHTML = materials.length ? materials.map(function (m) {
        var low = Number(m.stock) <= Number(m.reorder_level || 0);
        var movements = (state.data.transactions || []).filter(function (tx) { return String(tx.material_id) === String(m.id); });
        var sum = function (type) { return movements.filter(function (tx) { return tx.type === type; }).reduce(function (total, tx) { return total + Number(tx.quantity || 0); }, 0); };
        var issued = sum("issue"), returned = sum("return"), consumed = sum("consume"), wasted = sum("waste");
        return '<article class="con-resource-row"><div><strong>' + esc(m.name) + '</strong><small>' + esc(m.category || "Material") + ' · ' + esc(m.unit) + '</small></div><div class="con-resource-balance ' + (low ? 'is-low' : '') + '"><strong>' + esc(m.stock) + ' ' + esc(m.unit) + '</strong><small>' + (low ? 'Low stock' : 'Available') + (m.reorder_level ? ' · reorder at ' + esc(m.reorder_level) : '') + '</small><small>Site movements: ' + esc(issued) + ' issued · ' + esc(returned) + ' returned · ' + esc(consumed) + ' consumed · ' + esc(wasted) + ' wasted</small></div><div class="con-resource-row-actions">' + (state.data.permissions.receive ? '<button class="con-btn con-btn-secondary con-btn-sm" data-resource-move="receive" data-material="' + m.id + '">Receive</button>' : '') + (state.data.permissions.issue ? '<button class="con-btn con-btn-primary con-btn-sm" data-resource-move="issue" data-material="' + m.id + '">Issue</button>' : '') + '</div></article>';
      }).join("") : '<p class="con-side-empty">No materials are registered yet.</p>';
      var ledger = panel.querySelector("[data-resource-ledger]"); if (ledger) {
        var rows = (state.data.transactions || []).slice(0, 30);
        ledger.innerHTML = rows.length ? rows.map(function (tx) { return '<div class="con-resource-history-row"><span>' + esc(tx.type) + '</span><strong>' + esc(tx.quantity) + ' ' + esc(tx.unit) + '</strong><span>' + esc(tx.recipient || tx.notes || tx.activity_id || 'Site stock') + '</span><time>' + esc(new Date(tx.created_at).toLocaleString()) + '</time>' + (tx.type === 'issue' && state.data.permissions.report_usage ? '<button class="con-btn con-btn-secondary con-btn-sm" data-resource-reconcile="consume" data-issue="' + esc(tx.id) + '" data-material="' + esc(tx.material_id) + '">Record use</button><button class="con-btn con-btn-secondary con-btn-sm" data-resource-reconcile="return" data-issue="' + esc(tx.id) + '" data-material="' + esc(tx.material_id) + '">Record return</button><button class="con-btn con-btn-secondary con-btn-sm" data-resource-reconcile="waste" data-issue="' + esc(tx.id) + '" data-material="' + esc(tx.material_id) + '">Record waste</button>' : '') + '</div>'; }).join("") : '<p class="con-side-empty">No material movements recorded.</p>';
      }
      fillMovementOptions();
    }
    function renderEquipment() {
      var target = panel.querySelector("[data-resource-equipment-list]"); if (!target) return;
      var rows = state.data.equipment || [];
      target.innerHTML = rows.length ? rows.map(function (item) { var status = item.status || 'available'; var actions = ''; if (state.data.permissions.equipment) { if (status === 'assigned') actions = '<button class="con-btn con-btn-secondary con-btn-sm" data-equipment-action="return" data-equipment="' + esc(item.id) + '">Return</button>'; else actions = '<button class="con-btn con-btn-primary con-btn-sm" data-equipment-action="issue" data-equipment="' + esc(item.id) + '">Assign</button><button class="con-btn con-btn-secondary con-btn-sm" data-equipment-action="status" data-status="under_maintenance" data-equipment="' + esc(item.id) + '">Maintenance</button><button class="con-btn con-btn-secondary con-btn-sm" data-equipment-action="status" data-status="unavailable" data-equipment="' + esc(item.id) + '">Unavailable</button>' + (status !== 'available' ? '<button class="con-btn con-btn-secondary con-btn-sm" data-equipment-action="status" data-status="available" data-equipment="' + esc(item.id) + '">Mark available</button>' : ''); } return '<article class="con-resource-row"><div><strong>' + esc(item.title) + '</strong><small>' + esc(item.category || 'Equipment') + (item.identifier ? ' · ' + esc(item.identifier) : '') + '</small></div><div class="con-resource-balance"><strong>' + esc(status.replace(/_/g, ' ')) + '</strong><small>' + esc(item.assigned_to || item.condition || '') + '</small></div><div class="con-resource-row-actions">' + actions + '</div></article>'; }).join("") : '<p class="con-side-empty">No equipment has been registered for this site.</p>';
    }
    function renderRequests() {
      var target = panel.querySelector("[data-resource-request-list]"); if (!target) return;
      var requests = state.data.requests || [];
      target.innerHTML = requests.length ? requests.map(function (req) {
        var lines = (req.items || []).map(function (line) { var remaining = Math.max(0, Number(line.quantity || 0) - Number(line.issued_quantity || 0));
          var action = line.resource_type === 'material' && remaining > 0 && state.data.permissions.issue ? '<button class="con-btn con-btn-primary con-btn-sm" data-resource-request-issue="' + esc(req.id) + '" data-material="' + esc(line.resource_id) + '" data-quantity="' + remaining + '">Issue</button>' : '';
          if (line.resource_type === 'equipment' && remaining > 0 && state.data.permissions.equipment) { var asset = (state.data.equipment || []).find(function (e) { return e.status === 'available' && String(e.title).toLowerCase() === String(line.name).toLowerCase(); }); if (asset) action = '<button class="con-btn con-btn-primary con-btn-sm" data-resource-request-equipment="' + esc(req.id) + '" data-equipment="' + esc(asset.id) + '" data-activity="' + esc(req.activity_id) + '" data-recipient="' + esc(req.requested_by || '') + '">Assign</button>'; }
          return '<div class="con-resource-request-line"><div><strong>' + esc(line.name) + '</strong><small>' + esc(line.quantity) + ' ' + esc(line.unit) + ' requested · ' + esc(line.issued_quantity || 0) + ' issued' + (line.specifications ? ' · ' + esc(line.specifications) : '') + '</small></div>' + action + '</div>'; }).join("");
        var requestActions = (state.data.permissions.request ? '<button class="con-btn con-btn-secondary con-btn-sm" data-request-update="completion" data-request="' + esc(req.id) + '">Confirm work complete</button>' : '') + (state.data.permissions.request || state.data.permissions.fulfill ? '<button class="con-btn con-btn-secondary con-btn-sm" data-request-update="shortage" data-request="' + esc(req.id) + '">Report shortage / additional need</button>' : '');
        return '<details class="con-resource-request"><summary><span><strong>' + esc(req.activity_title || req.title) + '</strong><small>' + esc(req.status) + ' · ' + esc(req.requested_by || '') + '</small></span></summary><div class="con-resource-request-body">' + lines + (req.remarks ? '<p>' + esc(req.remarks) + '</p>' : '') + (req.shortage_note ? '<p class="is-low">Shortage: ' + esc(req.shortage_note) + '</p>' : '') + (requestActions ? '<div class="con-resource-row-actions">' + requestActions + '</div>' : '') + '</div></details>';
      }).join("") : '<p class="con-side-empty">No activity resource requests yet.</p>';
    }
    function fillMovementOptions() {
      var form = panel.querySelector("[data-resource-transaction-form]"); if (!form) return;
      var material = form.elements.material_id; var selected = material.value;
      material.innerHTML = (state.data.materials || []).map(function (m) { return '<option value="' + m.id + '">' + esc(m.name) + ' · ' + esc(m.stock) + ' ' + esc(m.unit) + '</option>'; }).join("");
      if (selected) material.value = selected;
      var activity = form.elements.activity_id; activity.innerHTML = '<option value="">Site-wide</option>' + (state.data.activities || []).map(function (a) { return '<option value="' + esc(a.id) + '">' + esc(a.title) + '</option>'; }).join("");
      var issue = form.elements.issue_id; issue.innerHTML = '<option value="">Select original issue</option>' + (state.data.transactions || []).filter(function (tx) { return tx.type === 'issue' && tx.material_id; }).map(function (tx) { var reconciled = (state.data.transactions || []).filter(function (other) { return other.issue_id === tx.id && ["return", "consume", "waste"].indexOf(other.type) !== -1; }).reduce(function (total, other) { return total + Number(other.quantity || 0); }, 0); var remaining = Number(tx.quantity || 0) - reconciled; return remaining > 1e-9 ? '<option value="' + esc(tx.id) + '" data-material="' + tx.material_id + '" data-request="' + esc(tx.request_id) + '">' + esc(remaining) + ' ' + esc(tx.unit) + ' remaining · ' + esc(tx.recipient || tx.activity_id || tx.created_at) + '</option>' : ''; }).join("");
    }
    function openMove(type, materialId, requestId, quantity, issueId) {
      var dialog = panel.querySelector("[data-resource-transaction-dialog]"); var form = panel.querySelector("[data-resource-transaction-form]"); if (!dialog || !form) return;
      fillMovementOptions();
      form.reset();
      var movementAlert = form.querySelector("[data-movement-alert]");
      if (movementAlert) { movementAlert.textContent = ""; movementAlert.hidden = true; }
      form.elements.type.value = type; form.elements.material_id.value = materialId || ""; form.elements.request_id.value = requestId || "";
      form.elements.idempotency_key.value = window.crypto && window.crypto.randomUUID ? window.crypto.randomUUID() : (Date.now().toString(36) + Math.random().toString(36).slice(2));
      form.elements.quantity.value = quantity || "";
      form.elements.issue_id.closest("label").hidden = ["return", "consume", "waste"].indexOf(type) === -1;
      var linkedRequest = requestId ? (state.data.requests || []).find(function (item) { return String(item.id) === String(requestId); }) : null;
      var requestDetails = form.querySelector("[data-movement-request-details]");
      if (linkedRequest && requestDetails) {
        var selectedMaterial = (state.data.materials || []).find(function (item) { return String(item.id) === String(materialId); });
        var requestedLine = (linkedRequest.items || []).find(function (line) {
          return String(line.resource_id || "") === String(materialId) ||
            (selectedMaterial && String(line.name).toLowerCase() === String(selectedMaterial.name).toLowerCase());
        });
        var issued = Number(requestedLine && requestedLine.issued_quantity || 0);
        requestDetails.innerHTML = '<strong>' + esc(linkedRequest.activity_title || "Site-wide request") + '</strong>' +
          '<span>Requested by ' + esc(linkedRequest.requested_by || "User") + '</span>' +
          '<span>Status: ' + esc(String(linkedRequest.status || "submitted").replace(/_/g, " ")) + '</span>' +
          (linkedRequest.created_at ? '<span>Requested ' + esc(new Date(linkedRequest.created_at).toLocaleString()) + '</span>' : '') +
          (requestedLine ? '<span>' + esc(requestedLine.name) + ': ' + esc(requestedLine.quantity) + ' ' + esc(requestedLine.unit) +
            ' requested · ' + esc(issued) + ' issued · ' + esc(Math.max(0, Number(requestedLine.quantity || 0) - issued)) + ' remaining</span>' +
            (requestedLine.specifications ? '<span>' + esc(requestedLine.specifications) + '</span>' : '') : '') +
          (linkedRequest.remarks ? '<span>' + esc(linkedRequest.remarks) + '</span>' : '');
        requestDetails.hidden = false;
        form.elements.recipient.value = linkedRequest.requested_by || "";
        form.elements.activity_id.value = linkedRequest.activity_id || "";
      } else if (requestDetails) { requestDetails.innerHTML = ""; requestDetails.hidden = true; }
      if (issueId) { form.elements.issue_id.value = issueId; var option = form.elements.issue_id.selectedOptions[0]; if (option) form.elements.request_id.value = option.dataset.request || ""; }
      var materialSelect = form.elements.material_id;
      materialSelect.dispatchEvent(new Event("change", { bubbles: true }));
      showWithinMainContent(dialog);
    }
    function openRegister(kind) {
      var dialog = panel.querySelector("[data-resource-register-dialog]"); var fields = panel.querySelector("[data-register-fields]"); var form = panel.querySelector("[data-resource-register-form]");
      form.dataset.kind = kind;
      fields.innerHTML = kind === 'material' ? '<label>Name<input name="name" required maxlength="160"></label><label>Category<input name="category" maxlength="80"></label><label>Unit<input name="unit" required maxlength="30" placeholder="bag, kg, m"></label><label>Reorder level<input name="reorder_level" type="number" min="0" step="any" value="0"></label>' : '<label>Equipment name<input name="name" required maxlength="180"></label><label>Category<input name="category" maxlength="80"></label><label>Asset identifier<input name="identifier" maxlength="80"></label><label>Condition<select name="condition"><option>serviceable</option><option>under maintenance</option><option>unavailable</option></select></label><label>Notes<textarea name="notes" maxlength="1000"></textarea></label>';
      showWithinMainContent(dialog);
    }
    function openRequest(activityId) {
      var dialog = requestDialog; var form = dialog && dialog.querySelector("[data-resource-request-form]"); if (!dialog || !form || !state.data) return;
      form.reset();
      var formAlert = dialog.querySelector("[data-resource-request-alert]"); if (formAlert) { formAlert.textContent = ""; formAlert.hidden = true; }
      var activity = form.elements.activity_id; activity.innerHTML = '<option value="">Site-wide request</option>' + (state.data.activities || []).map(function (a) { return '<option value="' + esc(a.id) + '">' + esc(a.title) + '</option>'; }).join("");
      if (activityId) activity.value = activityId;
      var lines = dialog.querySelector("[data-request-lines]"); lines.innerHTML = ""; addRequestLine(lines); showWithinMainContent(dialog);
    }
    function openEquipmentAssignment(equipmentId, requestId, activityId, recipient) {
      var dialog = panel.querySelector("[data-equipment-assignment-dialog]"); var form = panel.querySelector("[data-equipment-assignment-form]"); if (!dialog || !form) return;
      var assignmentAlert = form.querySelector("[data-equipment-assignment-alert]");
      if (assignmentAlert) { assignmentAlert.textContent = ""; assignmentAlert.hidden = true; }
      form.elements.equipment_id.value = equipmentId;
      form.elements.request_id.value = requestId || "";
      form.elements.recipient.value = recipient || "";
      form.elements.activity_id.innerHTML = '<option value="">Site-wide</option>' + (state.data.activities || []).map(function (a) { return '<option value="' + esc(a.id) + '">' + esc(a.title) + '</option>'; }).join("");
      if (activityId) form.elements.activity_id.value = activityId;
      showWithinMainContent(dialog);
    }
    function addRequestLine(target) {
      var row = document.createElement("div"); row.className = "con-resource-request-entry";
      row.innerHTML = '<label>Type<select data-line-type><option value="material">Material</option><option value="equipment">Equipment</option></select></label><div class="con-resource-pick-field"><span class="con-resource-field-label">Resource</span><button type="button" class="con-btn con-btn-secondary" data-resource-pick>Choose material</button><strong data-line-selected>No resource selected</strong><input data-line-name type="hidden"><input data-line-resource-id type="hidden"></div><div class="con-resource-stock-hint" data-line-stock aria-live="polite">Choose a resource to check current availability.</div><label>Quantity<input data-line-quantity type="number" min="0.001" step="any" required></label><label>Unit<input data-line-unit required maxlength="30" placeholder="e.g. bags, pieces, metres"></label><label>Specifications (optional)<input data-line-spec maxlength="1000"></label><button type="button" data-line-remove aria-label="Remove item">Remove</button>';
      var type = row.querySelector("[data-line-type]"), name = row.querySelector("[data-line-name]"), resourceId = row.querySelector("[data-line-resource-id]"), nameDisplay = row.querySelector("[data-line-selected]"), pickerButton = row.querySelector("[data-resource-pick]"), quantity = row.querySelector("[data-line-quantity]"), unit = row.querySelector("[data-line-unit]"), stockHint = row.querySelector("[data-line-stock]");
      function updateStockHint() {
        var requested = Number(quantity.value || 0), enteredName = name.value.trim().toLowerCase();
        if (!enteredName) { stockHint.textContent = "Choose a resource to check current availability."; stockHint.classList.remove("is-low"); return; }
        if (type.value === "material") {
          var match = (state.data.materials || []).find(function (item) { return item.name.toLowerCase() === enteredName; });
          if (!match) { stockHint.textContent = "New material. It will be added to the catalogue with this request."; stockHint.classList.remove("is-low"); return; }
          var remaining = Number(match.stock || 0), excessive = requested > remaining;
          stockHint.textContent = excessive ? "Available now: " + remaining + " " + match.unit + ". Request exceeds stock by " + (requested - remaining) + " " + match.unit + "." : "Available now: " + remaining + " " + match.unit + (requested ? ". " + Math.max(0, remaining - requested) + " would remain." : ".");
          stockHint.classList.toggle("is-low", excessive || remaining <= Number(match.reorder_level || 0));
        } else {
          var available = (state.data.equipment || []).filter(function (item) { return String(item.title || "").toLowerCase() === enteredName && String(item.status || "available") === "available"; }).length;
          stockHint.textContent = available + " available equipment item" + (available === 1 ? "" : "s") + " with this name.";
          stockHint.classList.toggle("is-low", available < requested);
        }
      }
      type.addEventListener("change", function () { name.value = ""; resourceId.value = ""; nameDisplay.textContent = "No resource selected"; pickerButton.textContent = "Choose " + (type.value === "material" ? "material" : "equipment"); unit.value = ""; updateStockHint(); });
      quantity.addEventListener("input", updateStockHint);
      pickerButton.addEventListener("click", function () { openResourcePicker(row); });
      row.querySelector("[data-line-remove]").addEventListener("click", function () { row.remove(); });
      row._setResource = function (item, isNew) {
        name.value = item.name; resourceId.value = isNew || type.value !== "material" ? "" : String(item.id || "");
        nameDisplay.textContent = item.name; unit.value = item.unit || unit.value || "unit";
        updateStockHint();
      };
      target.appendChild(row);
    }
    function renderResourcePicker() {
      var search = pickerDialog.querySelector("[data-resource-picker-search]"), options = pickerDialog.querySelector("[data-resource-picker-options]"), useNew = pickerDialog.querySelector("[data-resource-picker-new]"), selection = pickerDialog.querySelector("[data-resource-picker-selection]"), done = pickerDialog.querySelector("[data-resource-picker-done]"), query = (search.value || "").trim().toLowerCase(), type = state.activeRequestLine.querySelector("[data-line-type]").value;
      var items = type === "material" ? (state.data.materials || []).map(function (item) { return { id: item.id, name: item.name, unit: item.unit, stock: Number(item.stock || 0), category: item.category || "Material", status: "" }; }) : (state.data.equipment || []).map(function (item) { return { id: item.id, name: item.title, unit: "unit", stock: item.status === "available" ? 1 : 0, category: item.category || "Equipment", status: item.status || "available" }; });
      items = items.filter(function (item) { return item.name.toLowerCase().includes(query) || item.category.toLowerCase().includes(query); });
      options.innerHTML = items.length ? items.map(function (item) { var availability = type === "material" ? item.stock + " " + item.unit + " available" : item.status, selected = state.activePickerSelection && String(state.activePickerSelection.id || "") === String(item.id || "") && state.activePickerSelection.name === item.name; return '<button type="button" class="con-resource-picker-option" role="option" aria-selected="' + (selected ? "true" : "false") + '" data-picker-name="' + esc(item.name) + '" data-picker-id="' + esc(item.id) + '" data-picker-unit="' + esc(item.unit) + '"><strong>' + esc(item.name) + '</strong><small>' + esc(item.category) + ' · ' + esc(availability) + '</small></button>'; }).join("") : '<p class="con-side-empty">No matching saved resources.</p>';
      useNew.hidden = !query || items.some(function (item) { return item.name.toLowerCase() === query; });
      useNew.textContent = query ? 'Use “' + search.value.trim() + '” as a new ' + (type === "material" ? "material" : "equipment request") : "Use as a new resource";
      if (selection) selection.textContent = state.activePickerSelection ? "Selected: " + state.activePickerSelection.name : "Select one " + type + ", then choose Done.";
      if (done) done.disabled = !state.activePickerSelection;
    }
    function openResourcePicker(row) {
      state.activeRequestLine = row;
      var type = row.querySelector("[data-line-type]").value;
      pickerDialog.querySelector("[data-resource-picker-title]").textContent = type === "material" ? "Choose material" : "Choose equipment";
      pickerDialog.querySelector("[data-resource-picker-description]").textContent = type === "material" ? "Select one material from the site catalogue. Current stock and unit are shown for each item." : "Select one saved equipment item or enter a new requirement.";
      var existingName = row.querySelector("[data-line-name]").value;
      var existingId = row.querySelector("[data-line-resource-id]").value;
      var catalog = type === "material" ? (state.data.materials || []) : (state.data.equipment || []);
      var existing = catalog.find(function (item) { return String(type === "material" ? item.name : item.title) === existingName && (!existingId || String(item.id) === String(existingId)); });
      state.activePickerSelection = existingName ? { id: existing ? existing.id : "", name: existingName, unit: existing ? existing.unit || "unit" : row.querySelector("[data-line-unit]").value, isNew: !existing } : null;
      var search = pickerDialog.querySelector("[data-resource-picker-search]"); search.value = ""; renderResourcePicker(); showWithinMainContent(pickerDialog); search.focus();
    }
    if (pickerDialog) {
      var pickerSearch = pickerDialog.querySelector("[data-resource-picker-search]");
      if (pickerSearch) pickerSearch.addEventListener("input", renderResourcePicker);
      pickerDialog.addEventListener("close", function () { state.activeRequestLine = null; state.activePickerSelection = null; });
      pickerDialog.querySelectorAll("[data-resource-picker-close]").forEach(function (button) {
        button.addEventListener("click", function () { pickerDialog.close(); });
      });
      pickerDialog.addEventListener("click", function (event) {
        var option = event.target.closest("[data-picker-name]");
        if (option && state.activeRequestLine) {
          state.activePickerSelection = {
            id: option.dataset.pickerId,
            name: option.dataset.pickerName,
            unit: option.dataset.pickerUnit,
            isNew: false
          };
          renderResourcePicker();
          return;
        }
        var useNew = event.target.closest("[data-resource-picker-new]");
        if (useNew && state.activeRequestLine && pickerSearch.value.trim()) {
          state.activePickerSelection = { id: "", name: pickerSearch.value.trim(), unit: "", isNew: true };
          renderResourcePicker();
          return;
        }
        var done = event.target.closest("[data-resource-picker-done]");
        if (done && state.activeRequestLine && state.activePickerSelection) {
          state.activeRequestLine._setResource(state.activePickerSelection, state.activePickerSelection.isNew);
          pickerDialog.close();
        }
      });
    }
    panel.querySelectorAll("[data-resource-open]").forEach(function (button) { button.addEventListener("click", function () {
      if (["materials", "equipment", "requests"].indexOf(button.dataset.resourceOpen) !== -1) setPage(button.dataset.resourceOpen);
    }); });
    panel.querySelectorAll("[data-resource-back]").forEach(function (button) { button.addEventListener("click", function () { setPage("overview"); }); });
    var people = panel.querySelector('[data-resource-open="people"]'); if (people) people.addEventListener("click", function () {
      sessionStorage.setItem("constructionReturnSection", "resources");
      var url = "/employees/?construction_site=" + encodeURIComponent(siteId);
      if (typeof window.loadPage === "function") window.loadPage(url, document.querySelector('.sidebar_menu a[data-page="people"]'), "employees");
    });
    panel.querySelectorAll("[data-resource-navigate='suppliers']").forEach(function (suppliers) { suppliers.addEventListener("click", function () {
      var url = "/suppliers/?construction_site=" + encodeURIComponent(siteId);
      if (typeof window.loadPage === "function") window.loadPage(url, document.querySelector('.sidebar_menu a[data-page="people"]'), "suppliers");
    });
    });
    var addMat = panel.querySelector("[data-resource-add-material]"); if (addMat) addMat.addEventListener("click", function () { openRegister("material"); });
    var addEq = panel.querySelector("[data-resource-add-equipment]"); if (addEq) addEq.addEventListener("click", function () { openRegister("equipment"); });
    var addReq = panel.querySelector("[data-resource-request-action]"); if (addReq) addReq.addEventListener("click", function () { openRequest(""); });
    var planRequest = root.querySelector("[data-open-resource-request]"); if (planRequest) planRequest.addEventListener("click", function () { openRequest(""); });
    panel.querySelectorAll("[data-resource-dialog-close]").forEach(function (button) { button.addEventListener("click", function () { button.closest("dialog").close(); }); });
    if (requestDialog) requestDialog.querySelectorAll("[data-resource-dialog-close]").forEach(function (button) { button.addEventListener("click", function () { requestDialog.close(); }); });
    panel.addEventListener("click", function (event) {
      var move = event.target.closest("[data-resource-move]"); if (move) openMove(move.dataset.resourceMove, move.dataset.material);
      var reqIssue = event.target.closest("[data-resource-request-issue]"); if (reqIssue) openMove("issue", reqIssue.dataset.material, reqIssue.dataset.resourceRequestIssue, reqIssue.dataset.quantity);
      var reconcile = event.target.closest("[data-resource-reconcile]"); if (reconcile) openMove(reconcile.dataset.resourceReconcile, reconcile.dataset.material, "", "", reconcile.dataset.issue);
      var reqEquipment = event.target.closest("[data-resource-request-equipment]"); if (reqEquipment) openEquipmentAssignment(reqEquipment.dataset.equipment, reqEquipment.dataset.resourceRequest, reqEquipment.dataset.activity, reqEquipment.dataset.recipient);
      var updateRequest = event.target.closest("[data-request-update]"); if (updateRequest) { var note = updateRequest.dataset.requestUpdate === "completion" ? "Work completed" : window.prompt("Describe the shortage or additional requirement:"); if (note !== null) resourceCall("/sites/" + encodeURIComponent(siteId) + "/resources/requests/" + encodeURIComponent(updateRequest.dataset.request), "PATCH", { action: updateRequest.dataset.requestUpdate, note: note }).then(refresh).catch(function (e) { alertFor("[data-request-alert]", e.message); }); }
      var eqAction = event.target.closest("[data-equipment-action]"); if (eqAction) {
        if (eqAction.dataset.equipmentAction === "issue") openEquipmentAssignment(eqAction.dataset.equipment);
        else resourceCall("/sites/" + encodeURIComponent(siteId) + "/resources/equipment/" + encodeURIComponent(eqAction.dataset.equipment) + "/assignment", "POST", eqAction.dataset.equipmentAction === "status" ? { action: "status", status: eqAction.dataset.status } : { action: "return" }).then(refresh).catch(function (e) { alertFor("[data-equipment-alert]", e.message); });
      }
    });
    var registerForm = panel.querySelector("[data-resource-register-form]"); registerForm.addEventListener("submit", function (event) {
      event.preventDefault(); var values = Object.fromEntries(new FormData(registerForm).entries());
      var path = registerForm.dataset.kind === "material" ? "/materials" : "/equipment";
      resourceCall(resourceUrl + path, "POST", values).then(function () { registerForm.closest("dialog").close(); registerForm.reset(); return refresh(); }).catch(function (e) { alertFor("[data-resource-alert]", e.message); });
    });
    var txForm = panel.querySelector("[data-resource-transaction-form]"); txForm.addEventListener("change", function (event) {
      if (event.target.name === "type") { var linked = ["return", "consume", "waste"].indexOf(event.target.value) !== -1; txForm.elements.issue_id.closest("label").hidden = !linked; }
      if (event.target.name === "issue_id") { var opt = event.target.selectedOptions[0]; if (opt && opt.dataset.material) txForm.elements.material_id.value = opt.dataset.material; if (opt && opt.dataset.request) txForm.elements.request_id.value = opt.dataset.request; }
      if (event.target.name === "material_id") {
        var material = (state.data.materials || []).find(function (item) { return String(item.id) === String(event.target.value); });
        var materialDetails = txForm.querySelector("[data-movement-material-details]");
        if (materialDetails) {
          materialDetails.innerHTML = material ? '<strong>' + esc(material.name) + '</strong><span>Available stock: ' + esc(material.stock) + ' ' + esc(material.unit) + '</span>' +
            (material.reorder_level ? '<span>Reorder level: ' + esc(material.reorder_level) + ' ' + esc(material.unit) + '</span>' : '') : "";
          materialDetails.hidden = !material;
        }
      }
    });
    txForm.addEventListener("submit", function (event) {
      event.preventDefault(); var values = Object.fromEntries(new FormData(txForm).entries());
      resourceCall(resourceUrl + "/transactions", "POST", values).then(function () { txForm.closest("dialog").close(); txForm.reset(); return refresh(); }).catch(function (e) {
        var message = txForm.querySelector("[data-movement-alert]");
        if (message) { message.textContent = e.message; message.hidden = false; }
      });
    });
    var equipmentForm = panel.querySelector("[data-equipment-assignment-form]"); equipmentForm.addEventListener("submit", function (event) {
      event.preventDefault(); var values = Object.fromEntries(new FormData(equipmentForm).entries()); values.action = "issue";
      resourceCall("/sites/" + encodeURIComponent(siteId) + "/resources/equipment/" + encodeURIComponent(values.equipment_id) + "/assignment", "POST", values).then(function () { equipmentForm.closest("dialog").close(); return refresh(); }).catch(function (e) {
        var message = equipmentForm.querySelector("[data-equipment-assignment-alert]");
        if (message) { message.textContent = e.message; message.hidden = false; }
      });
    });
    var reqForm = requestDialog && requestDialog.querySelector("[data-resource-request-form]"); if (reqForm) reqForm.addEventListener("submit", function (event) {
      event.preventDefault(); if (reqForm.dataset.sending === "true") return; reqForm.dataset.sending = "true"; var submitButton = reqForm.querySelector('[type="submit"]'); if (submitButton) submitButton.disabled = true; var items = Array.from(requestDialog.querySelectorAll("[data-request-lines] .con-resource-request-entry")).map(function (row) {
        var kind = row.querySelector("[data-line-type]").value, name = row.querySelector("[data-line-name]").value.trim();
        return { resource_type: kind, resource_id: row.querySelector("[data-line-resource-id]").value, name: name, quantity: row.querySelector("[data-line-quantity]").value, unit: row.querySelector("[data-line-unit]").value, specifications: row.querySelector("[data-line-spec]").value };
      });
      resourceCall(resourceUrl + "/requests", "POST", { activity_id: reqForm.elements.activity_id.value, remarks: reqForm.elements.remarks.value, items: items }).then(function () { reqForm.closest("dialog").close(); showToast(root, "Resource request submitted."); return refresh(); }).catch(function (e) { var message = requestDialog.querySelector("[data-resource-request-alert]"); if (message) { message.textContent = e.message; message.hidden = false; } }).then(function () { reqForm.dataset.sending = "false"; if (submitButton) submitButton.disabled = false; });
    });
    var addLine = requestDialog && requestDialog.querySelector("[data-request-add-line]"); if (addLine) addLine.addEventListener("click", function () { addRequestLine(requestDialog.querySelector("[data-request-lines]")); });
    root._openResourceRequest = openRequest;
    refresh().catch(function (error) { var status = panel.querySelector("[data-resource-status]"); if (status) { status.textContent = error.message || "Resources could not be loaded."; status.hidden = false; } });
    var requestedPage = sessionStorage.getItem("constructionResourcePage");
    if (requestedPage) { sessionStorage.removeItem("constructionResourcePage"); setPage(requestedPage); }
  }

  // -----------------------------------------------------------------------
  // Permission-aware visibility is presentation-only; the server enforces each action.
  // -----------------------------------------------------------------------
  function applyPermissionVisibility(root) {
    var permissions = [];
    try {
      permissions = JSON.parse(root.dataset.permissions || "[]");
    } catch (error) {
      console.error("Could not read Construction permissions.", error);
      permissions = [];
    }

    var nodes = root.querySelectorAll("[data-permission]");
    for (var i = 0; i < nodes.length; i++) {
      var allowed = nodes[i].dataset.permission.split(",").map(function (s) { return s.trim(); });
      nodes[i].classList.toggle("con-hidden", !allowed.some(function (code) {
        return permissions.indexOf(code) !== -1;
      }));
    }
  }

  // -----------------------------------------------------------------------
  // Header actions
  // -----------------------------------------------------------------------
  function bindHeaderActions(root) {
    // Construction pages are fragments inside the dashboard shell. Keep the
    // breadcrumb/back action in that shell instead of letting the browser
    // replace the entire document with the standalone route.
    onClick(root, '[data-action="back-to-projects"]', function (el, evt) {
      evt.preventDefault();
      loadOverviewIntoMainContent(root, el.href || "/construction/");
    });

    onClick(root, '[data-action="open-add-site"]', function () {
      openModal(root, "add-site");
    });

    onClick(root, '[data-action="open-activities-attention"]', function () {
      setActivitiesAttentionView(root, true);
    });

    onClick(root, '[data-action="back-to-construction-overview"]', function (el, evt) {
      evt.preventDefault();
      setConstructionOverviewView(root, "overview");
    });

    onClick(root, '[data-action="open-people-directory"]', function () {
      goToPeopleModule(root);
    });
  }

  function setActivitiesAttentionView(root, open) {
    setConstructionOverviewView(root, open ? "activities" : "overview");
  }

  function setConstructionOverviewView(root, viewName) {
    var isOverview = viewName === "overview";
    var isActivities = viewName === "activities";
    root.querySelectorAll("[data-construction-overview]").forEach(function (element) {
      element.classList.toggle("con-overview-inactive", !isOverview);
    });
    var activitiesView = root.querySelector("[data-activities-attention-view]");
    var activitiesButton = root.querySelector('[data-action="open-activities-attention"]');
    var rootCrumb = root.querySelector("[data-construction-root-crumb]");
    var rootCrumbLink = root.querySelector('[data-action="back-to-construction-overview"]');
    var separator = root.querySelector("[data-construction-crumb-separator]");
    var activitiesCrumb = root.querySelector("[data-activities-crumb]");
    if (activitiesView) {
      activitiesView.classList.toggle("con-hidden", !isActivities);
      activitiesView.setAttribute("aria-hidden", String(!isActivities));
    }
    if (activitiesButton) activitiesButton.setAttribute("aria-expanded", String(isActivities));
    if (rootCrumb) rootCrumb.classList.toggle("con-hidden", !isOverview);
    if (rootCrumbLink) rootCrumbLink.classList.toggle("con-hidden", isOverview);
    if (separator) separator.classList.toggle("con-hidden", isOverview);
    if (activitiesCrumb) activitiesCrumb.classList.toggle("con-hidden", !isActivities);
    if (!isOverview) {
      var heading = root.querySelector("#con-activities-attention-title");
      if (heading) heading.focus();
    } else {
      if (activitiesButton) activitiesButton.focus();
    }
  }

  function bindWorkforceView(root) {
    var activityList = root.querySelector("[data-workforce-activity-list]");
    var activityTableBody = activityList && activityList.querySelector("tbody");
    var categoryFilter = root.querySelector("[data-activity-category]");
    var sortSelect = root.querySelector("[data-activity-sort]");
    var count = root.querySelector("[data-activity-count]");
    if (activityList && activityTableBody && categoryFilter && sortSelect) {
      function sortActivities() {
        var activities = Array.prototype.slice.call(
          activityList.querySelectorAll("tr.con-activity-item[data-activity-type]")
        );
        var selectedCategory = categoryFilter.value;
        var sortBy = sortSelect.value;
        activities.forEach(function (item) {
          item.classList.toggle(
            "con-hidden",
            selectedCategory !== "all" && item.dataset.activityType !== selectedCategory
          );
        });
        activities.sort(function (a, b) {
          if (sortBy === "title" || sortBy === "site") {
            var dataKey = sortBy === "title" ? "activityTitle" : "activitySite";
            var aText = a.dataset[dataKey] || "";
            var bText = b.dataset[dataKey] || "";
            return aText.localeCompare(bText, undefined, { sensitivity: "base" });
          }
          var aDate = Date.parse(a.dataset.activityDate) || 0;
          var bDate = Date.parse(b.dataset.activityDate) || 0;
          return sortBy === "oldest" ? aDate - bDate : bDate - aDate;
        });
        activities.forEach(function (item) { activityTableBody.appendChild(item); });
        if (count) {
          var visibleCount = activities.filter(function (item) { return !item.classList.contains("con-hidden"); }).length;
          count.textContent = String(visibleCount);
        }
        var noMatch = root.querySelector("[data-activity-no-match]");
        if (noMatch) noMatch.classList.toggle("con-hidden", !activities.length || activities.some(function (item) {
          return !item.classList.contains("con-hidden");
        }));
      }
      categoryFilter.addEventListener("change", sortActivities);
      sortSelect.addEventListener("change", sortActivities);
      sortActivities();
    }

    onClick(root, '[data-action="toggle-workforce-list"]', function (button) {
      var list = root.querySelector("#" + button.dataset.target);
      if (!list) return;
      var expanded = button.getAttribute("aria-expanded") !== "true";
      button.setAttribute("aria-expanded", String(expanded));
      button.textContent = expanded ? "Collapse" : "Expand";
      list.classList.toggle("con-hidden", !expanded);
      var controls = button.closest(".con-side-card").querySelector(".con-activity-controls");
      if (controls && button.dataset.target === "recent-activity-table") {
        controls.classList.toggle("con-hidden", !expanded);
        var noMatch = button.closest(".con-side-card").querySelector("[data-activity-no-match]");
        if (noMatch) {
          var activityItems = button.closest(".con-side-card").querySelector("[data-workforce-activity-list]");
          var hasVisibleActivity = activityItems && activityItems.querySelector("tr.con-activity-item:not(.con-hidden)");
          var hasActivities = activityItems && activityItems.querySelector("tr.con-activity-item[data-activity-type]");
          noMatch.classList.toggle("con-hidden", !expanded || !hasActivities || Boolean(hasVisibleActivity));
        }
      }
    });

    onClick(root, '[data-action="clear-recent-activity"]', function (button) {
      if (!window.confirm("Clear the Recent Activity feed? This only hides current feed entries; it does not delete site records or activity history.")) return;
      var tableBody = root.querySelector("#recent-activity-table tbody");
      if (!tableBody) {
        showToast(root, "The recent activity list is unavailable.");
        return;
      }

      button.disabled = true;
      button.textContent = "Clearing…";
      apiRequest("/activities/clear", "POST")
        .then(function () {
          tableBody.querySelectorAll(".con-activity-item, .con-activity-empty").forEach(function (row) {
            row.remove();
          });
          var emptyRow = document.createElement("tr");
          var emptyCell = document.createElement("td");
          emptyRow.className = "con-activity-empty";
          emptyCell.className = "con-table-empty";
          emptyCell.colSpan = 4;
          emptyCell.textContent = "Recent activity cleared. New activities will appear here.";
          emptyRow.appendChild(emptyCell);
          tableBody.appendChild(emptyRow);
          if (count) count.textContent = "0";
          var noMatch = root.querySelector("[data-activity-no-match]");
          if (noMatch) noMatch.classList.add("con-hidden");
          showToast(root, "Recent activity cleared. Site records and histories were not deleted.");
        })
        .catch(function (error) {
          showToast(root, error.message || "Could not clear recent activity.");
        })
        .then(function () {
          button.disabled = false;
          button.textContent = "Clear activity";
        });
    });
  }

  function loadOverviewIntoMainContent(root, url) {
    var mainContent = document.getElementById("mainContent");
    if (!mainContent) {
      showToast(root, "Main content area was not found.");
      return;
    }

    mainContent.classList.add("loading");
    fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" } })
      .then(function (response) {
        if (!response.ok) throw new Error("Could not load construction projects.");
        return response.text();
      })
      .then(function (html) {
        mainContent.innerHTML = html;
        var constructionRoot = mainContent.querySelector("[data-module='construction']");
        if (constructionRoot && window.initializeConstruction) {
          window.initializeConstruction(constructionRoot);
        }
      })
      .catch(function (error) {
        console.error("Construction project loading error:", error);
        showToast(root, error.message || "Could not load construction projects.");
      })
      .then(function () { mainContent.classList.remove("loading"); });
  }

  // People lives outside this module, so ask the dashboard's fragment
  // loader to show Employees inside #mainContent. The module query seeds the
  // People page's module filter while leaving its unit filter at All Units.
  function goToPeopleModule(root, query) {
    var url = "/employees/?module=Construction" + (query ? "&" + query : "");
    var router = window.loadPage;

    if (typeof router === "function") {
      var peopleLink = document.querySelector('.sidebar_menu a[data-page="people"]');
      if (peopleLink) {
        router(url, peopleLink, "employees");
        return;
      }
    }

    var mainContent = document.getElementById("mainContent");
    if (!mainContent) {
      showToast(root, "Main content area was not found.");
      return;
    }

    mainContent.classList.add("loading");
    fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" } })
      .then(function (response) {
        if (!response.ok) throw new Error("Could not load Workers & People.");
        return response.text();
      })
      .then(function (html) {
        mainContent.innerHTML = html;
        if (typeof window.initializeEmployees === "function") {
          window.initializeEmployees();
        }
      })
      .catch(function (error) {
        console.error("Construction people loading error:", error);
        showToast(root, error.message || "Could not load Workers & People.");
      })
      .then(function () { mainContent.classList.remove("loading"); });
  }

  // -----------------------------------------------------------------------
  // Summary tile navigation
  // -----------------------------------------------------------------------
  function bindTileNav(root) {
    onClick(root, "[data-nav]", function (el) {
      var target = el.dataset.nav;
      var detail = { source: "construction", target: target };
      var evt;
      try {
        evt = new CustomEvent("app:navigate", { detail: detail, bubbles: true });
      } catch (e) {
        evt = document.createEvent("CustomEvent");
        evt.initCustomEvent("app:navigate", true, true, detail);
      }
      root.dispatchEvent(evt);
    });
  }

  // -----------------------------------------------------------------------
// Site section navigation
// -----------------------------------------------------------------------
// Handles navigation between the sections of an individual construction
// site. The host application can intercept app:navigate and load the
// requested section into #mainContent without a full-page navigation.
//
// Expected markup:
//   data-site-section="overview"
//   data-site-section="planning"
//   data-site-section="procurement"
//   data-site-section="resources"
//   data-site-section="quality-safety"
//   data-site-section="finance"
//   data-site-section="documents"
//   data-site-section="handover"
//
// The current site ID is taken from the construction root:
//   data-site-id="123"
//
// Alternatively, the section element itself may provide data-site-id.

function bindSiteSectionNavigation(root) {
  var navItems = root.querySelectorAll(".con-site-nav-item");
  var panels = root.querySelectorAll(".con-site-panel");

  if (!navItems.length) {
    console.warn("Construction: no site navigation items found.");
    return;
  }

  if (!panels.length) {
    console.warn("Construction: no site panels found.");
    return;
  }

  function showSection(section) {
    console.log("Construction site section:", section);

    // -----------------------------------------
    // Update active navigation item
    // -----------------------------------------
    for (var i = 0; i < navItems.length; i++) {
      var item = navItems[i];
      var selected = item.dataset.section === section;

      item.classList.toggle(
        "con-site-nav-active",
        selected
      );
      item.setAttribute("aria-selected", selected ? "true" : "false");
      item.setAttribute("tabindex", selected ? "0" : "-1");
    }

    // -----------------------------------------
    // Show the selected panel
    // -----------------------------------------
    for (var j = 0; j < panels.length; j++) {
      var panel = panels[j];
      var panelName = panel.dataset.panel;

      var active = panelName === section;

      panel.classList.toggle("con-hidden", !active);
      panel.classList.toggle("con-site-panel-active", active);
      panel.hidden = !active;

      // The stylesheet hides every panel by default, so the active panel
      // must be explicitly displayed as well as marked active.
      panel.style.display = active ? "block" : "none";
    }
  }

  // Bind navigation
  for (var i = 0; i < navItems.length; i++) {
    (function (item) {
      item.addEventListener("click", function (evt) {
        evt.preventDefault();
        if (item.disabled || item.getAttribute("aria-disabled") === "true") return;

        var section = item.dataset.section;

        if (!section) return;

        showSection(section);
      });
      item.addEventListener("keydown", function (evt) {
        if (evt.key !== "ArrowRight" && evt.key !== "ArrowLeft" && evt.key !== "Home" && evt.key !== "End") return;
        evt.preventDefault();
        var index = Array.prototype.indexOf.call(navItems, item);
        if (evt.key === "Home") index = 0;
        else if (evt.key === "End") index = navItems.length - 1;
        else index = (index + (evt.key === "ArrowRight" ? 1 : -1) + navItems.length) % navItems.length;
        if (navItems[index].disabled || navItems[index].getAttribute("aria-disabled") === "true") return;
        navItems[index].focus();
        showSection(navItems[index].dataset.section);
      });
    })(navItems[i]);
  }

  // -----------------------------------------
  // Determine initial section
  // -----------------------------------------
  var initialItem = root.querySelector(
    ".con-site-nav-item.con-site-nav-active"
  );

  var initialSection = initialItem
    ? initialItem.dataset.section
    : "overview";
  var returnSection = window.sessionStorage.getItem("constructionReturnSection");
  if (returnSection && Array.prototype.some.call(navItems, function (item) { return item.dataset.section === returnSection; })) {
    initialSection = returnSection;
    window.sessionStorage.removeItem("constructionReturnSection");
  }

  showSection(initialSection);
}

  // -----------------------------------------------------------------------
  // Site cards: open site, per-card menu
  // -----------------------------------------------------------------------
  function bindProjectFilters(root) {
    var search = root.querySelector("[data-site-search]");
    var status = root.querySelector("[data-site-status-filter]");
    var grid = root.querySelector("[data-sites-grid]");
    if (!grid || (!search && !status)) return;
    var count = root.querySelector(".con-section-meta");
    var empty = document.createElement("p");
    empty.className = "con-empty-mini";
    empty.dataset.filterEmpty = "true";
    empty.textContent = "No projects match these filters.";
    function apply() {
      var cards = grid.querySelectorAll(".con-site-card");
      var term = search ? search.value.trim().toLowerCase() : "";
      var selectedStatus = status ? status.value : "all";
      var visible = 0;
      for (var i = 0; i < cards.length; i++) {
        var card = cards[i];
        var text = [card.querySelector(".con-site-name") && card.querySelector(".con-site-name").textContent,
          card.dataset.client, card.dataset.location, card.dataset.projectCode].join(" ").toLowerCase();
        var matches = (!term || text.indexOf(term) !== -1) && (selectedStatus === "all" || card.dataset.status === selectedStatus);
        card.classList.toggle("con-hidden", !matches);
        if (matches) visible++;
      }
      if (count) count.textContent = visible + (visible === 1 ? " project" : " projects");
      if (cards.length) {
        if (visible === 0) grid.appendChild(empty);
        else if (empty.parentNode) empty.remove();
      }
    }
    if (search) search.addEventListener("input", apply);
    if (status) status.addEventListener("change", function () {
      var selected = status.value;
      apiGet("/sites?status=" + encodeURIComponent(selected)).then(function (response) {
        if (!response || !response.success || !Array.isArray(response.data)) throw new Error("Could not load sites.");
        grid.querySelectorAll(".con-site-card").forEach(function (card) { card.remove(); });
        var priorEmpty = grid.querySelector("[data-filter-empty]"); if (priorEmpty) priorEmpty.remove();
        response.data.forEach(function (site) { grid.appendChild(buildSiteCard(site)); });
        if (!response.data.length) grid.appendChild(empty.cloneNode(true));
        apply();
      }).catch(function (error) { showToast(root, error.message); });
    });
  }

  function bindSiteCards(root) {
    function openCard(card) {
      if (card.dataset.status === "archived") {
        var menuButton = card.querySelector('[data-action="toggle-site-menu"]');
        if (menuButton) menuButton.click();
        showToast(root, "Restore this site or delete it permanently from its menu.");
        return;
      }
      var siteId = card.dataset.siteId;
      var detail = { source: "construction", target: "site", siteId: siteId };
      var evt;
      try {
        evt = new CustomEvent("app:navigate", { detail: detail, bubbles: true, cancelable: true });
      } catch (e) {
        evt = document.createEvent("CustomEvent");
        evt.initCustomEvent("app:navigate", true, true, detail);
      }
      root.dispatchEvent(evt);

      // If the host app is listening for app:navigate, it should call
      // evt.preventDefault() to take over routing (e.g. swap #mainContent
      // via AJAX without a full page load). If nothing intercepted it —
      // no listener registered yet, or it chose not to handle "site" —
      // fall back to a real navigation so the button isn't a dead end.
      // This makes the module work out of the box while staying fully
      // overridable once real routing exists.
      if (!evt.defaultPrevented) {
        loadSiteIntoMainContent(siteId, root, card);
        return;
      }

      showToast(root, "Opening " + siteCardName(card) + "…");
    }
    onClick(root, ".con-site-card", function (card, evt) {
      if (evt.target.closest("button,a,input,select,textarea,[role=menu]")) return;
      openCard(card);
    });
    root.addEventListener("keydown", function (evt) {
      var card = evt.target.closest && evt.target.closest(".con-site-card[role=link]");
      if (card && (evt.key === "Enter" || evt.key === " ")) { evt.preventDefault(); openCard(card); }
    });

    onClick(root, '[data-action="toggle-site-menu"]', function (el, evt) {
      evt.stopPropagation();
      var menu = el.parentElement.querySelector(".con-site-menu");
      if (!menu) return;
      var willOpen = menu.classList.contains("con-hidden");
      closeAllSiteMenus(root);
      if (willOpen) {
        menu.classList.remove("con-hidden");
        el.setAttribute("aria-expanded", "true");
      }
    });

    onClick(root, '[data-action="upload-to-site"]', function (el) {
      var card = closest(el, ".con-site-card");
      var siteId = card ? card.dataset.siteId : "";
      var name = card ? siteCardName(card) : "this site";
      closeAllSiteMenus(root);
      var modal = root.querySelector('[data-modal="upload"]');
      if (modal) modal.dataset.targetSiteId = siteId;
      var label = root.querySelector("[data-upload-target-label]");
      if (label) label.textContent = "Add a file to " + name + "'s Documents area.";
      openModal(root, "upload");
    });

    onClick(root, '[data-action="view-alerts"]', function (el) {
      closeAllSiteMenus(root);
      setActivitiesAttentionView(root, true);
      var alertsCard = root.querySelector('[aria-labelledby="con-attention-alerts-title"]');
      if (alertsCard && alertsCard.scrollIntoView) alertsCard.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    onClick(root, '[data-action="archive-site"]', function (el) {
      var card = closest(el, ".con-site-card"); if (!card) return;
      if (!window.confirm("Archive �" + siteCardName(card) + "�? You can restore it later.")) return;
      apiRequest("/sites/" + encodeURIComponent(card.dataset.siteId), "DELETE").then(function () {
        card.remove(); showToast(root, "Site archived.");
        if (root.querySelector("[data-site-status-filter]").value === "archived") root.querySelector("[data-site-status-filter]").dispatchEvent(new Event("change"));
      }).catch(function (error) { showToast(root, error.message); });
    });
    onClick(root, '[data-action="restore-site"]', function (el) {
      var card = closest(el, ".con-site-card"); if (!card) return;
      apiRequest("/sites/" + encodeURIComponent(card.dataset.siteId) + "/restore", "POST").then(function () {
        card.remove(); showToast(root, "Site restored.");
        var filter = root.querySelector("[data-site-status-filter]"); if (filter && filter.value === "archived") filter.dispatchEvent(new Event("change"));
      }).catch(function (error) { showToast(root, error.message); });
    });
    onClick(root, '[data-action="permanently-delete-site"]', function (el) {
      var card = closest(el, ".con-site-card"); if (!card) return;
      if (!window.confirm("Permanently delete �" + siteCardName(card) + "� and all its site records? This cannot be undone.")) return;
      apiRequest("/sites/" + encodeURIComponent(card.dataset.siteId) + "/permanent", "DELETE").then(function () {
        card.remove(); showToast(root, "Archived site permanently deleted.");
        var filter = root.querySelector("[data-site-status-filter]"); if (filter && filter.value === "archived") filter.dispatchEvent(new Event("change"));
      }).catch(function (error) { showToast(root, error.message); });
    });
  }

  function loadSiteIntoMainContent(siteId, root, el) {
  var mainContent = document.getElementById("mainContent");

  if (!mainContent) {
    showToast(root, "Main content area was not found.");
    return;
  }

  var name = siteCardName(el);

  showToast(root, "Opening " + name + "…");

  fetch("/construction/site/" + encodeURIComponent(siteId), {
    headers: {
      "X-Requested-With": "XMLHttpRequest"
    }
  })
    .then(function (response) {
      if (!response.ok) {
        throw new Error("Could not load the site.");
      }
      return response.text();
    })
    .then(function (html) {
      mainContent.innerHTML = html;

      var constructionRoot =
        mainContent.querySelector("[data-module='construction']");

      if (constructionRoot && window.initializeConstruction) {
        window.initializeConstruction(constructionRoot);
      }
    })
    .catch(function (error) {
      console.error("Construction site loading error:", error);
      showToast(root, error.message || "Could not open the site.");
    });
}

  function closeAllSiteMenus(root) {
    var menus = root.querySelectorAll(".con-site-menu");
    for (var i = 0; i < menus.length; i++) menus[i].classList.add("con-hidden");
    var btns = root.querySelectorAll('[data-action="toggle-site-menu"]');
    for (var j = 0; j < btns.length; j++) btns[j].setAttribute("aria-expanded", "false");
  }

  function siteCardName(el) {
    var card = closest(el, ".con-site-card");
    if (!card) return "site";
    var nameEl = card.querySelector(".con-site-name");
    return nameEl ? nameEl.textContent : "site";
  }

  // -----------------------------------------------------------------------
  // Modals (shared open/close plumbing)
  // -----------------------------------------------------------------------
  function bindModals(root) {
    onClick(root, "[data-action=close-modal]", function (el) {
      var overlay = closest(el, ".con-modal-overlay");
      if (overlay) closeModalEl(overlay);
    });

    var overlays = root.querySelectorAll(".con-modal-overlay");
    for (var i = 0; i < overlays.length; i++) {
      overlays[i].addEventListener("click", function (evt) {
        if (evt.target === this) closeModalEl(this);
      });
    }
  }

  function openModal(root, name) {
    var overlay = root.querySelector('[data-modal="' + name + '"]');
    if (!overlay) return;
    overlay.classList.remove("con-hidden");
    overlay.setAttribute("aria-hidden", "false");
    var firstField = overlay.querySelector("input, select, textarea");
    if (firstField) {
      window.setTimeout(function () { firstField.focus(); }, 0);
    }
  }

  function closeModalEl(overlay) {
    overlay.classList.add("con-hidden");
    overlay.setAttribute("aria-hidden", "true");
  }

  function closeAllModals(root) {
    var overlays = root.querySelectorAll(".con-modal-overlay");
    for (var i = 0; i < overlays.length; i++) closeModalEl(overlays[i]);
  }

  // -----------------------------------------------------------------------
  // Site operational records
  // -----------------------------------------------------------------------
  function bindSiteRecordActions(root) {
    var siteId = root.dataset.siteId;
    if (!siteId || !root.querySelector('[data-panel="overview"]')) return;
    var form = root.querySelector('[data-form="site-record"]');
    var uploadInput = root.querySelector("[data-site-document-input]");
    if (!form) return;

    var recordLabels = {
      "phases": "Project phases", "tasks": "Tasks", "material-requests": "Material requests",
      "purchase-orders": "Purchase orders", "deliveries": "Deliveries", "contractors": "Suppliers and contractors", "workers": "Workforce",
      "materials": "Materials", "equipment": "Equipment", "maintenance": "Equipment maintenance",
      "issues": "Issues", "risks": "Risks",
      "safety-incidents": "Safety incidents", "inspections": "Inspections", "defects": "Defects",
      "expenses": "Expenses", "change-orders": "Change orders", "handover-items": "Handover checklist",
      "documents": "Documents", "photos": "Site photos", "progress": "Progress updates"
    };
    var recordTypes = Object.keys(recordLabels);
    var procurementRecordTypes = ["material-requests", "purchase-orders", "deliveries"];
    var resourceOwnedRecordTypes = ["workers", "materials", "equipment", "maintenance", "contractors"];

    // Procurement has its own request/order/delivery workflow UI and persisted
    // records. Remove legacy generic record sections from older injected DOMs.
    procurementRecordTypes.forEach(function (type) {
      var legacySection = root.querySelector('[data-record-section="' + type + '"]');
      if (legacySection) legacySection.remove();
    });
    resourceOwnedRecordTypes.forEach(function (type) {
      var legacySection = root.querySelector('[data-record-section="' + type + '"]');
      if (legacySection) legacySection.remove();
    });

    function listFor(type) {
      var panelName = type === "phases" || type === "tasks" ? "planning" :
        ["material-requests", "purchase-orders", "deliveries"].indexOf(type) !== -1 ? "procurement" :
        ["workers", "materials", "equipment", "maintenance", "contractors"].indexOf(type) !== -1 ? "resources" :
        ["issues", "risks", "safety-incidents", "inspections", "defects"].indexOf(type) !== -1 ? "quality" :
        ["expenses", "change-orders"].indexOf(type) !== -1 ? "finance" :
        ["documents", "photos"].indexOf(type) !== -1 ? "documents" :
        type === "progress" ? "overview" : "handover";
      var panel = root.querySelector('[data-panel="' + panelName + '"]');
      if (!panel) return null;
      var section = panel.querySelector('[data-record-section="' + type + '"]');
      if (!section) {
        section = document.createElement("section");
        section.className = "con-section";
        section.dataset.recordSection = type;
        var heading = document.createElement("div");
        heading.className = "con-section-head";
        var title = document.createElement("h2");
        title.className = "con-section-title";
        title.textContent = recordLabels[type];
        heading.appendChild(title);
        var list = document.createElement("div");
        list.className = "con-list-card";
        list.dataset.recordList = type;
        section.appendChild(heading);
        section.appendChild(list);
        panel.appendChild(section);
      }
      return section.querySelector("[data-record-list]");
    }

    function addRecordItem(type, record) {
      var list = listFor(type);
      if (!list) return;
      var empty = list.querySelector("[data-record-empty]");
      if (empty) empty.remove();
      var row = document.createElement("div");
      row.className = "con-work-row";
      row.dataset.recordId = record.id;
      row.dataset.recordType = type;
      var name = document.createElement(type === "documents" ? "a" : "strong");
      name.textContent = record.title || record.name || "Record";
      if (type === "documents") {
        name.href = API_BASE + "/sites/" + encodeURIComponent(siteId) + "/documents/" + encodeURIComponent(record.id) + "/download";
        name.setAttribute("download", "");
      }
      var details = document.createElement("span");
      details.textContent = [record.due_date || record.date, record.description || record.notes].filter(Boolean).join(" · ");
      var main = document.createElement("div");
      main.className = "con-work-main";
      main.appendChild(name);
      main.appendChild(details);
      var status = document.createElement("select");
      status.className = "con-record-status";
      status.setAttribute("aria-label", "Update " + (record.title || "record") + " status");
      ["open", "planned", "submitted", "in_progress", "blocked", "completed", "cancelled"].forEach(function (value) {
        var option = document.createElement("option");
        option.value = value;
        option.textContent = value.replace(/_/g, " ");
        option.selected = value === record.status;
        status.appendChild(option);
      });
      status.dataset.recordStatus = "true";
      var remove = document.createElement("button");
      remove.type = "button";
      remove.className = "con-btn con-btn-ghost con-btn-sm";
      remove.textContent = "Remove";
      remove.dataset.recordDelete = "true";
      remove.setAttribute("aria-label", "Remove " + (record.title || "record"));
      row.appendChild(main);
      row.appendChild(status);
      row.appendChild(remove);
      list.appendChild(row);
    }

    recordTypes.filter(function (type) {
      return ["tasks", "phases", "milestones"].indexOf(type) === -1 &&
        procurementRecordTypes.indexOf(type) === -1 && resourceOwnedRecordTypes.indexOf(type) === -1;
    }).forEach(function (type) {
      apiGet("/sites/" + encodeURIComponent(siteId) + "/records/" + type)
        .then(function (res) {
          var list = listFor(type);
          if (!res || !res.success || !Array.isArray(res.data)) throw new Error("Could not load " + recordLabels[type].toLowerCase() + ".");
          if (!res.data.length) {
            var empty = document.createElement("p");
            empty.className = "con-side-empty";
            empty.dataset.recordEmpty = "true";
            empty.textContent = "No " + recordLabels[type].toLowerCase() + " recorded yet.";
            list.appendChild(empty);
          }
          res.data.slice().reverse().forEach(function (record) { addRecordItem(type, record); });
        })
        .catch(function () {});
    });

    onClick(root, '[data-action="new-record"]', function (button) {
      form.dataset.recordType = button.dataset.recordType;
      form.dataset.recordId = "";
      form.reset();
      var progressField = form.querySelector("[data-progress-field]");
      if (progressField) progressField.classList.toggle("con-hidden", button.dataset.recordType !== "progress");
      form.querySelectorAll("[data-planning-field]").forEach(function (field) { field.classList.toggle("con-hidden", button.dataset.recordType !== "tasks"); });
      form.querySelectorAll("[data-phase-field], [data-milestone-field]").forEach(function (field) { field.classList.add("con-hidden"); });
      form.querySelectorAll("[data-template-settings-field], [data-inherit-settings-field]").forEach(function (field) { field.classList.add("con-hidden"); });
      var heading = root.querySelector("#con-record-title");
      if (heading) heading.textContent = "Add " + (recordLabels[button.dataset.recordType] || "site record").replace(/s$/, "");
      openModal(root, "site-record");
    });

    onClick(root, '[data-action="upload-site-document"]', function () {
      if (uploadInput) uploadInput.click();
    });
    onClick(root, '[data-action="show-record-list"]', function (button) {
      var list = listFor(button.dataset.recordType);
      var section = list && closest(list, "[data-record-section]");
      if (section && section.scrollIntoView) section.scrollIntoView({ behavior: "smooth", block: "center" });
      else showToast(root, "This section is not available.");
    });
    onClick(root, '[data-action="show-site-panel"]', function (button) {
      var tab = root.querySelector('.con-site-nav-item[data-section="' + button.dataset.panel + '"]');
      if (tab) tab.click();
    });
    if (uploadInput) {
      uploadInput.addEventListener("change", function () {
        if (!uploadInput.files.length) return;
        var body = new FormData();
        Array.prototype.forEach.call(uploadInput.files, function (file) { body.append("documents", file); });
        fetch(API_BASE + "/sites/" + encodeURIComponent(siteId) + "/documents", { method: "POST", body: body })
          .then(function (response) { return response.json().then(function (result) { if (!response.ok || !result.success) throw new Error(result.error && result.error.message || "Upload failed."); return result; }); })
          .then(function (result) { (Array.isArray(result.data) ? result.data : result.data.saved || []).forEach(function (doc) { addRecordItem("documents", { id: doc.id, title: doc.original_name, status: "uploaded", description: "Uploaded just now" }); }); showToast(root, "Document upload completed."); })
          .catch(function (error) { showToast(root, error.message || "Could not upload documents."); })
          .then(function () { uploadInput.value = ""; });
      });
    }

    form.addEventListener("submit", function (evt) {
      evt.preventDefault();
      var type = form.dataset.recordType;
      var planState = root._constructionPlan || { activities: [], phases: [], milestones: [] };
      var payload = {
        title: form.elements.title.value.trim(),
        status: form.elements.status.value,
        priority: form.elements.priority.value,
        due_date: form.elements.due_date.value,
        amount: form.elements.amount.value,
        quantity: form.elements.quantity.value,
        percent: form.elements.percent.value,
        description: form.elements.description.value.trim()
      };
      if (type === "tasks" || type === "phases") {
        var settings = {};
        var settingsLines = form.elements.template_settings.value.split(/\r?\n/);
        for (var settingsIndex = 0; settingsIndex < settingsLines.length; settingsIndex += 1) {
          var settingsLine = settingsLines[settingsIndex].trim();
          if (!settingsLine) continue;
          var separator = settingsLine.indexOf("=");
          if (separator <= 0) {
            showToast(root, "Enter template settings as key = value, one setting per line.");
            return;
          }
          var settingName = settingsLine.slice(0, separator).trim();
          var settingValue = settingsLine.slice(separator + 1).trim();
          if (!settingName || Object.prototype.hasOwnProperty.call(settings, settingName)) {
            showToast(root, "Template setting names must be non-empty and unique.");
            return;
          }
          settings[settingName] = settingValue;
        }
        payload.settings = settings;
      }
      if (type === "milestones") {
        payload.target_date = payload.due_date;
        payload.phase_id = form.elements.milestone_phase_id.value || "";
        payload.order = planState.milestones.reduce(function (max, item) { return Math.max(max, Number(item.order || 0)); }, -1) + 1;
        delete payload.due_date;
      }
      if (type === "tasks") {
        payload.phase_id = form.elements.phase_id.value || "";
        payload.parent_id = form.elements.parent_id.value || "";
        payload.inherit_settings = form.elements.inherit_settings.checked;
        if (form.dataset.planGroup === "true") payload.is_group = true;
        payload.start_date = form.elements.start_date.value;
        payload.duration = form.elements.duration.value;
        payload.progress = form.elements.progress.value || 0;
        payload.dependencies = Array.prototype.filter.call(form.elements.dependencies.options, function (option) { return option.selected; }).map(function (option) { return option.value; });
        payload.assigned_to = form.elements.assigned_to.value.trim();
        payload.assigned_employee_id = form.elements.assigned_employee_id.value || "";
        payload.assigned_employment_type = form.elements.assigned_employment_type.value || "";
        payload.contract_amount = form.elements.contract_amount.value || "";
        if (payload.assigned_employment_type.toLowerCase() === "contract" && form.elements.contract_amount_display.value) {
          payload.contract_amount = form.elements.contract_amount_display.value;
        }
        var siblings = planState.activities.filter(function (item) { return String(item.phase_id || "") === String(payload.phase_id || "") && String(item.parent_id || "") === String(payload.parent_id || ""); });
        payload.order = siblings.reduce(function (max, item) { return Math.max(max, Number(item.order || 0)); }, -1) + 1;
      }
      if (type === "phases") payload.position = (form.elements.phase_position.value || "last").trim();
      if (!payload.title) return;
      if (type === "progress" && payload.percent === "") { showToast(root, "Enter the updated progress percentage."); return; }
      ["priority", "due_date", "amount", "quantity", "percent", "description", "start_date", "duration"].forEach(function (key) { if (payload[key] === "") delete payload[key]; });
      var submit = form.querySelector("[data-submit-record]");
      setBusy(submit, true, "Saving…");
      var recordPath = "/sites/" + encodeURIComponent(siteId) + "/records/" + type;
      var savePromise = form.dataset.recordId
        ? apiRequest(recordPath + "/" + encodeURIComponent(form.dataset.recordId), "PATCH", payload)
        : apiPost(recordPath, payload).then(function (res) {
          if (!res || !res.success) throw new Error(res && res.error && res.error.message || "Could not save record.");
          return res.data;
        });
      savePromise
        .then(function (res) {
          if (["tasks", "phases", "milestones"].indexOf(type) === -1) addRecordItem(type, res);
          closeAllModals(root);
          form.reset();
          form.dataset.recordId = "";
          if (["tasks", "phases", "milestones"].indexOf(type) !== -1 && typeof root._refreshConstructionPlan === "function") {
            var focus = type === "tasks"
              ? { phaseId: res.phase_id || payload.phase_id, parentId: res.parent_id || payload.parent_id, taskId: res.id || form.dataset.recordId, isGroup: res.is_group || payload.is_group }
              : type === "phases" ? { phaseId: res.id || "" } : null;
            return root._refreshConstructionPlan(focus).then(function () { showToast(root, "Record saved."); });
          }
          showToast(root, "Record saved.");
        })
        .catch(function (error) { showToast(root, error.message || "Could not save record."); })
        .then(function () { setBusy(submit, false, "Save record"); });
    });

    root.addEventListener("change", function (evt) {
      var status = evt.target.closest ? evt.target.closest("[data-record-status]") : null;
      if (!status) return;
      var row = closest(status, "[data-record-id]");
      if (!row) return;
      apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/" + row.dataset.recordType + "/" + encodeURIComponent(row.dataset.recordId), "PATCH", { status: status.value })
        .catch(function (error) { showToast(root, error.message || "Could not update status."); });
    });
    onClick(root, "[data-record-delete]", function (button) {
      var row = closest(button, "[data-record-id]");
      if (!row) return;
      apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/" + row.dataset.recordType + "/" + encodeURIComponent(row.dataset.recordId), "DELETE")
        .then(function () { row.remove(); })
        .catch(function (error) { showToast(root, error.message || "Could not remove record."); });
    });
  }

  function apiRequest(path, method, body) {
    var options = { method: method, headers: { Accept: "application/json" } };
    if (body) { options.headers["Content-Type"] = "application/json"; options.body = JSON.stringify(body); }
    return fetch(API_BASE + path, options).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (result) {
        if (!response.ok || !result.success) throw new Error(result.error && result.error.message || "Request failed.");
        return result.data;
      });
    });
  }

  function setProjectProfileDialog(root, open) {
    var dialog = root.querySelector("[data-project-profile-dialog]");
    var scrim = root.querySelector("[data-project-profile-scrim]");
    if (!dialog || !scrim) return;
    if (!open) {
      dialog.removeAttribute("open");
      scrim.hidden = true;
      if (dialog._constructionPosition) {
        window.removeEventListener("resize", dialog._constructionPosition);
        window.removeEventListener("scroll", dialog._constructionPosition, true);
        dialog._constructionPosition = null;
      }
      return;
    }
    function positionWithinContent() {
      var content = document.getElementById("mainContent") || root;
      var rect = content.getBoundingClientRect();
      var left = Math.max(8, rect.left);
      var right = Math.min(window.innerWidth - 8, rect.right);
      var top = Math.max(8, rect.top);
      var bottom = Math.min(window.innerHeight - 8, rect.bottom > top ? rect.bottom : window.innerHeight - 8);
      var width = Math.max(0, right - left);
      var height = Math.max(0, bottom - top);
      var centerX = left + width / 2;
      var centerY = top + height / 2;
      dialog.style.setProperty("--con-edit-center-x", centerX + "px");
      dialog.style.setProperty("--con-edit-center-y", centerY + "px");
      dialog.style.setProperty("--con-edit-max-width", Math.max(180, width - 16) + "px");
      dialog.style.setProperty("--con-edit-max-height", Math.max(120, height - 16) + "px");
      scrim.style.left = left + "px";
      scrim.style.top = top + "px";
      scrim.style.width = width + "px";
      scrim.style.height = height + "px";
    }
    positionWithinContent();
    if (!dialog._constructionPosition) {
      dialog._constructionPosition = positionWithinContent;
      window.addEventListener("resize", dialog._constructionPosition);
      window.addEventListener("scroll", dialog._constructionPosition, true);
    }
    scrim.hidden = false;
    dialog.setAttribute("open", "");
  }

  function bindProjectOverviewEditor(root) {
    var dialog = root.querySelector("[data-project-profile-dialog]");
    var form = root.querySelector("[data-project-profile-form]");
    var siteId = root.dataset.siteId;
    if (!dialog || !form || !siteId) return;
    bindLocationCapture(form, root);

    onClick(root, "[data-project-profile-edit]", function () {
      setProjectProfileDialog(root, true);
      var firstField = form.querySelector("input, select, textarea");
      if (firstField) firstField.focus();
    });
    onClick(root, '[data-action="choose-site-foreman-edit"]', function () {
      var event;
      try { event = new CustomEvent("construction:choose-foreman-edit", { bubbles: true }); }
      catch (error) { event = document.createEvent("Event"); event.initEvent("construction:choose-foreman-edit", true, false); }
      root.dispatchEvent(event);
    });
    onClick(root, '[data-action="clear-site-foreman-edit"]', function () {
      form.elements.foreman_employee_id.value = "";
      var name = root.querySelector("[data-profile-foreman-name]"); if (name) name.textContent = "No foreman selected";
      var clear = root.querySelector('[data-action="clear-site-foreman-edit"]'); if (clear) clear.hidden = true;
    });
    root.querySelectorAll("[data-project-profile-close]").forEach(function (button) {
      button.addEventListener("click", function () { setProjectProfileDialog(root, false); });
    });
    var scrim = root.querySelector("[data-project-profile-scrim]");
    if (scrim) scrim.addEventListener("click", function () { setProjectProfileDialog(root, false); });
    dialog.addEventListener("keydown", function (event) {
      if (event.key === "Escape") { event.preventDefault(); setProjectProfileDialog(root, false); return; }
      if (event.key !== "Tab") return;
      var focusable = Array.prototype.filter.call(dialog.querySelectorAll('button:not([disabled]),input:not([disabled]):not([type="hidden"]),select:not([disabled]),textarea:not([disabled]),[href],[tabindex]:not([tabindex="-1"])'), function (el) { return !el.hidden; });
      if (!focusable.length) return;
      if (event.shiftKey && document.activeElement === focusable[0]) { event.preventDefault(); focusable[focusable.length - 1].focus(); }
      else if (!event.shiftKey && document.activeElement === focusable[focusable.length - 1]) { event.preventDefault(); focusable[0].focus(); }
    });
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      if (!form.reportValidity()) return;
      var values = new FormData(form);
      var site = {};
      ["name", "client", "project_type", "status", "location", "latitude", "longitude", "start_date", "expected_completion", "contract_value", "budget", "description", "foreman_employee_id"].forEach(function (key) {
        site[key] = values.get(key);
      });
      if (!site.location || !String(site.location).trim() || values.get("latitude") === "" || values.get("longitude") === "") {
        showToast(root, "Capture a valid site location before saving.");
        return;
      }
      ["contract_value", "budget", "latitude", "longitude"].forEach(function (key) { site[key] = Number(site[key] || 0); });
      var setup = {};
      ["building_type", "basement", "roof_type", "structural_system"].forEach(function (key) { setup[key] = values.get(key) || ""; });
      setup.project_type = site.project_type;
      setup.floors = values.get("floors") ? Number(values.get("floors")) : null;

      var submit = form.querySelector('[type="submit"]');
      setBusy(submit, true, "Saving�");
      apiRequest("/sites/" + encodeURIComponent(siteId) + "/project-profile", "PATCH", { site: site, setup: setup })
        .then(function (result) {
          var updated = result.site;
          var savedSetup = result.setup || setup;
          var money = function (amount) {
            var currency = updated.budget_currency || "KSh";
            amount = Number(amount || 0);
            if (amount >= 1000000) return currency + " " + (amount / 1000000).toFixed(1) + "M";
            if (amount >= 1000) return currency + " " + Math.round(amount / 1000) + "K";
            return currency + " " + Math.round(amount);
          };
          var display = {
            name: updated.name || "Not provided", project_code: updated.project_code || "Not provided",
            client: updated.client || "Not provided", project_type: (updated.project_type || "").replace(/_/g, " ").replace(/\b\w/g, function (c) { return c.toUpperCase(); }),
            status: updated.status_label || updated.status, manager: updated.manager || "Not assigned",
            foreman: updated.supervisor || "Not assigned",
            location: updated.location || "Not provided", start_date: updated.start_date || "Not set",
            expected_completion: updated.expected_completion || "Not set", building_type: savedSetup.building_type || "Not recorded",
            floors: savedSetup.floors || "Not recorded", basement: savedSetup.basement ? savedSetup.basement.charAt(0).toUpperCase() + savedSetup.basement.slice(1) : "Not recorded",
            roof_type: savedSetup.roof_type || "Not recorded", structural_system: savedSetup.structural_system || "Not recorded",
            floor_area: savedSetup.floor_area ? Number(savedSetup.floor_area).toLocaleString() + " square metres" : "Not provided",
            contract_value: money(updated.contract_value), budget: money(updated.budget), description: updated.description || "No description provided."
          };
          Object.keys(display).forEach(function (key) {
            root.querySelectorAll('[data-profile-field="' + key + '"]').forEach(function (node) { node.textContent = display[key]; });
          });
          root.querySelectorAll("[data-profile-site-name]").forEach(function (node) { node.textContent = updated.name; });
          root.dataset.siteName = updated.name;
          var foremanName = root.querySelector("[data-profile-foreman-name]"); if (foremanName) foremanName.textContent = updated.supervisor || "No foreman selected";
          var clearForeman = root.querySelector('[data-action="clear-site-foreman-edit"]'); if (clearForeman) clearForeman.hidden = !updated.foreman_employee_id;
          root.dataset.projectType = updated.project_type;
          if (typeof root._refreshConstructionPlan === "function") root._refreshConstructionPlan();
          setProjectProfileDialog(root, false);
          showToast(root, "Project details saved.");
        })
        .catch(function (error) { showToast(root, error.message || "Could not save project details."); })
        .then(function () { setBusy(submit, false, "Save project details"); });
    });
  }

  function bindSiteConfiguration(root) {
    var siteId = root.dataset.siteId;
    var panel = root.querySelector("[data-site-configuration]");
    var form = root.querySelector("[data-site-configuration-form]");
    if (!siteId || !panel || !form) return;
    onClick(root, '[data-action="start-site-configuration"]', function () {
      var intro = panel.querySelector("[data-setup-intro]");
      if (intro) intro.hidden = true;
      form.hidden = false;
      var first = form.querySelector("select,input");
      if (first) first.focus();
    });
    onClick(root, '[data-action="cancel-site-configuration"]', function () {
      form.hidden = true;
      var intro = panel.querySelector("[data-setup-intro]");
      if (intro) intro.hidden = false;
    });
    onClick(root, '[data-action="choose-site-foreman"]', function () {
      var event;
      try { event = new CustomEvent("construction:choose-foreman", { bubbles: true }); }
      catch (error) { event = document.createEvent("Event"); event.initEvent("construction:choose-foreman", true, false); }
      root.dispatchEvent(event);
    });
    onClick(root, '[data-action="clear-site-foreman"]', function () {
      form.elements.foreman_employee_id.value = "";
      panel.querySelector("[data-foreman-name]").textContent = "No foreman selected";
      var clear = panel.querySelector('[data-action="clear-site-foreman"]');
      if (clear) clear.hidden = true;
    });
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      if (!form.reportValidity()) return;
      var setup = {};
      ["project_type", "building_type", "floors", "basement", "roof_type", "structural_system", "foreman_employee_id"].forEach(function (key) {
        setup[key] = form.elements[key].value;
      });
      setup.floors = Number(setup.floors);
      var submit = form.querySelector('[type="submit"]');
      setBusy(submit, true, "Saving�");
      apiRequest("/sites/" + encodeURIComponent(siteId) + "/configuration", "PATCH", { setup: setup })
        .then(function (data) {
          root.dataset.isConfigured = "true";
          root.querySelectorAll("[data-configured-content]").forEach(function (el) {
            el.hidden = false;
            el.setAttribute("aria-hidden", "false");
          });
          panel.hidden = true;
          root.querySelectorAll("[data-requires-config]").forEach(function (tab) {
            tab.disabled = false;
            tab.removeAttribute("aria-disabled");
            tab.removeAttribute("title");
          });
          var result = data.setup || {};
          var display = {
            project_type: (result.project_type || setup.project_type).replace(/_/g, " ").replace(/\b\w/g, function (c) { return c.toUpperCase(); }),
            building_type: result.building_type || setup.building_type,
            floors: result.floors || setup.floors,
            basement: (result.basement || setup.basement).charAt(0).toUpperCase() + (result.basement || setup.basement).slice(1),
            roof_type: result.roof_type || setup.roof_type,
            structural_system: result.structural_system || setup.structural_system,
            foreman: data.site && data.site.supervisor || "Not assigned"
          };
          Object.keys(display).forEach(function (key) {
            root.querySelectorAll('[data-profile-field="' + key + '"]').forEach(function (el) { el.textContent = display[key]; });
          });
          if (typeof root._refreshConstructionPlan === "function") root._refreshConstructionPlan();
          showToast(root, "Site configuration saved. Planning and procurement are ready.");
        })
        .catch(function (error) { showToast(root, error.message || "Could not save site configuration."); })
        .then(function () { setBusy(submit, false, "Save and continue"); });
    });
  }

  // Planning views share the same saved phase, task and milestone records.
  function bindPlanningWorkspace(root) {
    var workspace = root.querySelector("[data-planning-workspace]");
    var siteId = root.dataset.siteId;
    if (!workspace || !siteId) return;
    var plan = { phases: [], activities: [], milestones: [], setup: null };
    var planUiKey = "construction-planning-ui:" + siteId;
    var planUi = loadPlanUi();
    var draggedTaskId = "";
    var drawingTool = "freehand";
    var drawingZoom = 1;
    var stroke = null;
    var preferredEmployeeId = "";
    var preferredEmployeeUnitId = "";

    function loadPlanUi() {
      var fallback = { expandedPhases: [], expandedTasks: [], view: "activities" };
      try {
        var saved = JSON.parse(window.localStorage.getItem(planUiKey) || "null");
        if (!saved || typeof saved !== "object") return fallback;
        return {
          expandedPhases: Array.isArray(saved.expandedPhases) ? saved.expandedPhases.map(String) : [],
          expandedTasks: Array.isArray(saved.expandedTasks) ? saved.expandedTasks.map(String) : [],
          view: ["activities", "schedule", "milestones", "drawing", "resource-transactions"].indexOf(saved.view) !== -1 ? saved.view : "activities"
        };
      } catch (error) { return fallback; }
    }

    var resourceHistoryLoading = false;
    function loadResourceHistory() {
      var content = workspace.querySelector("[data-resource-history-content]");
      var status = workspace.querySelector("[data-resource-history-status]");
      if (!content || resourceHistoryLoading) return;
      resourceHistoryLoading = true;
      if (status) { status.textContent = "Loading resource transactions…"; status.hidden = false; }

      function fetchHistory(path) {
        return fetch(API_BASE + path, { headers: { Accept: "application/json" } }).then(function (response) {
          return response.json().catch(function () { return {}; }).then(function (result) {
            if (!response.ok) throw new Error(typeof result.error === "string" ? result.error : (result.error && result.error.message) || "History could not be loaded.");
            return result.data || result;
          });
        });
      }
      var base = "/sites/" + encodeURIComponent(siteId);
      var paths = [base + "/resources", base + "/procurement/orders", base + "/procurement/deliveries", base + "/procurement/suppliers"];
      return Promise.all(paths.map(function (path) {
        return fetchHistory(path).then(function (data) { return { data: data }; }).catch(function (error) { return { error: error }; });
      })).then(function (results) {
        var escapeHtml = function (value) { return String(value == null ? "" : value).replace(/[&<>"']/g, function (character) { return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[character]; }); };
        var resource = results[0].data || {};
        var orders = results[1].data && results[1].data.orders || [];
        var deliveries = results[2].data && results[2].data.deliveries || [];
        var suppliers = results[3].data && results[3].data.suppliers || [];
        var materialById = {};
        (resource.materials || []).forEach(function (item) { materialById[String(item.id)] = item; });
        var activityById = {};
        (resource.activities || []).forEach(function (item) { activityById[String(item.id)] = item.title; });
        var requestById = {};
        (resource.requests || []).forEach(function (item) { requestById[String(item.id)] = item; });
        var supplierById = {};
        suppliers.forEach(function (supplier) { supplierById[String(supplier.id)] = supplier.name; });
        var orderById = {};
        orders.forEach(function (order) { orderById[String(order.id)] = order; });
        var dateText = function (value) {
          if (!value) return "—";
          var date = new Date(value);
          return isNaN(date.getTime()) ? String(value) : date.toLocaleString();
        };
        var transactions = resource.transactions || [];
        var transactionRows = transactions.map(function (transaction) {
          var material = materialById[String(transaction.material_id)];
          var request = requestById[String(transaction.request_id)];
          var activity = activityById[String(transaction.activity_id)];
          var recipient = transaction.recipient || (request && request.requested_by) || transaction.notes || "Site stock";
          return "<tr><td><span class=\"con-resource-history-type is-" + escapeHtml(transaction.type) + "\">" + escapeHtml(String(transaction.type || "movement").replace(/_/g, " ")) + "</span></td>" +
            "<td>" + escapeHtml(transaction.material_name || (material && material.name) || "Material") + "</td>" +
            "<td><strong>" + escapeHtml(transaction.quantity) + " " + escapeHtml(transaction.unit) + "</strong></td>" +
            "<td>" + escapeHtml(recipient) + "</td><td>" + escapeHtml(activity || "Site-wide") + "</td><td>" + escapeHtml(dateText(transaction.created_at)) + "</td></tr>";
        }).join("");
        var orderCards = orders.slice().reverse().map(function (order) {
          var supplier = supplierById[String(order.supplier_id)] || ("Supplier " + (order.supplier_id || ""));
          var lines = (order.items || []).map(function (item) {
            var material = materialById[String(item.item_id)];
            return "<li><span>" + escapeHtml(item.name || (material && material.name) || "Material") + "</span><strong>" + escapeHtml(item.quantity) + " " + escapeHtml(item.unit || (material && material.unit) || "") + "</strong></li>";
          }).join("");
          var events = (order.history || []).slice().reverse().map(function (entry) {
            return "<li><time>" + escapeHtml(dateText(entry.at)) + "</time><span>" + escapeHtml(entry.event || "Order updated") + (entry.by ? " · " + escapeHtml(entry.by) : "") + "</span></li>";
          }).join("");
          return "<article class=\"con-resource-order-card\"><header><div><strong>" + escapeHtml(order.reference || "Purchase order") + "</strong><small>" + escapeHtml(supplier) + " · " + escapeHtml(dateText(order.created_at)) + "</small></div><span class=\"con-resource-history-type is-order\">" + escapeHtml(String(order.status || "draft").replace(/_/g, " ")) + "</span></header>" +
            (order.expected_date ? "<p>Expected " + escapeHtml(order.expected_date) + "</p>" : "") + "<ul>" + (lines || "<li>Material details unavailable</li>") + "</ul>" +
            (events ? "<details class=\"con-resource-order-history\"><summary>Order history (" + (order.history || []).length + ")</summary><ul>" + events + "</ul></details>" : "") + "</article>";
        }).join("");
        var deliveryCards = deliveries.slice().reverse().map(function (delivery) {
          var order = orderById[String(delivery.order_id)];
          var lines = (delivery.items || []).map(function (item) {
            var material = materialById[String(item.item_id)];
            var received = item.received == null ? 0 : item.received;
            var accepted = item.accepted == null ? 0 : item.accepted;
            var rejected = item.rejected == null ? 0 : item.rejected;
            return "<li><span>" + escapeHtml(item.name || (material && material.name) || "Material") + "</span><strong>" + escapeHtml(received) + " received · " + escapeHtml(accepted) + " accepted · " + escapeHtml(rejected) + " rejected</strong></li>";
          }).join("");
          return "<article class=\"con-resource-order-card\"><header><div><strong>" + escapeHtml(delivery.delivery_note_ref || delivery.reference || "Delivery") + "</strong><small>" + escapeHtml(order && order.reference || "Purchase order") + " · " + escapeHtml(dateText(delivery.received_at || delivery.created_at)) + "</small></div><span class=\"con-resource-history-type is-delivery\">" + escapeHtml(String(delivery.status || "received").replace(/_/g, " ")) + "</span></header>" +
            "<ul>" + (lines || "<li>No material quantities recorded</li>") + "</ul></article>";
        }).join("");
        var errorCount = results.filter(function (result) { return !!result.error; }).length;
        content.innerHTML = '<div class="con-resource-history-section"><h3>Issued quantities &amp; stock movements</h3>' +
          (results[0].error ? '<p class="con-resource-history-error">Could not load stock transactions: ' + escapeHtml(results[0].error.message) + '</p>' :
            (transactionRows ? '<div class="con-resource-history-table-wrap"><table class="con-table"><thead><tr><th>Movement</th><th>Material</th><th>Quantity</th><th>Recipient</th><th>Activity</th><th>Date</th></tr></thead><tbody>' + transactionRows + '</tbody></table></div>' : '<p class="con-side-empty">No stock movements recorded.</p>')) +
          '</div><div class="con-resource-history-section"><h3>Material orders</h3>' +
          (results[1].error ? '<p class="con-resource-history-error">Could not load purchase orders: ' + escapeHtml(results[1].error.message) + '</p>' : (orderCards || '<p class="con-side-empty">No material orders recorded for this site.</p>')) +
          (results[3].error ? '<p class="con-resource-history-error">Supplier names are unavailable: ' + escapeHtml(results[3].error.message) + '</p>' : '') +
          '</div><div class="con-resource-history-section"><h3>Deliveries</h3>' +
          (results[2].error ? '<p class="con-resource-history-error">Could not load deliveries: ' + escapeHtml(results[2].error.message) + '</p>' : (deliveryCards || '<p class="con-side-empty">No material deliveries recorded for this site.</p>')) + '</div>';
        if (status) {
          status.textContent = errorCount ? "Some transaction history could not be loaded. See the affected section for details." : "";
          status.hidden = !errorCount;
        }
      }).catch(function (error) {
        if (status) { status.textContent = error.message || "Resource transaction history could not be loaded."; status.hidden = false; }
      }).then(function () { resourceHistoryLoading = false; });
    }

    function savePlanUi() {
      try { window.localStorage.setItem(planUiKey, JSON.stringify(planUi)); } catch (error) { /* storage can be unavailable in private browsing */ }
    }

    function setExpanded(key, id, expanded) {
      var values = planUi[key];
      id = String(id);
      planUi[key] = expanded ? (values.indexOf(id) === -1 ? values.concat(id) : values) : values.filter(function (value) { return value !== id; });
      savePlanUi();
    }

    function restorePlanningView() {
      workspace.querySelectorAll("[data-plan-view]").forEach(function (tab) {
        var active = tab.dataset.planView === planUi.view;
        tab.classList.toggle("is-active", active);
        tab.setAttribute("aria-selected", String(active));
      });
      workspace.querySelectorAll("[data-plan-panel]").forEach(function (section) {
        section.classList.toggle("con-hidden", section.dataset.planPanel !== planUi.view);
      });
    }

    function loadPlan() {
      return apiRequest("/sites/" + encodeURIComponent(siteId) + "/planning", "GET")
        .then(function (data) { plan = data; root._constructionPlan = data; renderPlan(); resumeEmployeeDirectoryAssignment(); })
        .catch(function (error) { showToast(root, error.message || "Could not load the project plan."); });
    }

    function renderPlan() {
      var empty = workspace.querySelector("[data-plan-empty]");
      var content = workspace.querySelector("[data-plan-content]");
      var setupForm = workspace.querySelector('[data-form="plan-setup"]');
      if (setupForm && plan.setup) {
        ["floors", "building_type", "basement", "roof_type", "structural_system", "floor_area"].forEach(function (field) {
          if (plan.setup[field] !== undefined && plan.setup[field] !== null && plan.setup[field] !== "") {
            setupForm.elements[field].value = plan.setup[field];
          }
        });
      }
      // A phase is part of the Activities workspace even before its first task
      // is added, so phase-only plans must render the tree as well.
      var hasPlan = plan.phases.length > 0 || plan.activities.length > 0;
      if (empty) empty.hidden = hasPlan;
      if (content) content.hidden = !hasPlan;
      workspace.querySelectorAll('[data-action="add-milestone"]').forEach(function (button) { button.disabled = !hasPlan; });
      var progress = Number(plan.progress || 0);
      var summaryProgress = root.querySelector("[data-site-progress]");
      var overviewProgress = root.querySelector("[data-overall-progress]");
      var currentPhase = root.querySelector("[data-site-current-phase]");
      if (summaryProgress) summaryProgress.innerHTML = progress.toFixed(1) + '<span class="con-tile-unit">%</span>';
      if (overviewProgress) overviewProgress.textContent = progress.toFixed(1);
      if (currentPhase) currentPhase.textContent = plan.current_phase || "Not set";
      populatePlanSelect(workspace.querySelector("[data-annotation-activity]"), plan.activities, "", "No linked activity");
      if (!hasPlan) return;
      renderActivityTree();
      restorePlanningView();
      renderSchedule();
      renderMilestones();
      refreshDrawing();
      if (planUi.view === "resource-transactions") loadResourceHistory();
    }

    function createButton(text, action, taskId, className) {
      var button = document.createElement("button");
      button.type = "button";
      button.className = className || "con-btn con-btn-ghost con-btn-sm";
      button.textContent = text;
      button.dataset.planAction = action;
      if (taskId) button.dataset.planId = taskId;
      return button;
    }

    function renderActivityTree() {
      var tree = workspace.querySelector("[data-activity-tree]");
      if (!tree) return;
      tree.replaceChildren();
      var phases = plan.phases.slice().sort(byOrder);
      phases.forEach(function (phase) {
        var phaseTasks = plan.activities.filter(function (item) { return String(item.phase_id) === String(phase.id); });
        var phaseComplete = phaseTasks.length > 0 && phaseTasks.every(function (item) { return item.status === "completed"; });
        var section = document.createElement("section");
        section.className = "con-plan-phase" + (phaseComplete ? " is-completed" : "");
        section.dataset.phaseId = phase.id;
        var head = document.createElement("div");
        head.className = "con-plan-phase-head";
        var phaseToggle = document.createElement("button");
        phaseToggle.type = "button"; phaseToggle.className = "con-tree-toggle";
        phaseToggle.dataset.phaseToggle = "true"; phaseToggle.setAttribute("aria-expanded", "false");
        phaseToggle.setAttribute("aria-label", "Expand " + phase.title);
        var title = document.createElement("h3");
        title.textContent = phase.title;
        var pct = document.createElement("span");
        pct.className = "con-plan-percent";
        pct.textContent = Math.round(Number(phase.progress || 0)) + "%";
        var track = document.createElement("div");
        track.className = "con-progress-track";
        var fill = document.createElement("div");
        fill.className = "con-progress-fill";
        fill.style.width = Math.max(0, Math.min(100, Number(phase.progress || 0))) + "%";
        track.appendChild(fill);
        var actions = document.createElement("div");
        actions.className = "con-plan-actions";
        var add = createButton("Add activity", "add-in-phase", phase.id);
        var addGroup = createButton("Add group", "add-group-in-phase", phase.id);
        var edit = createButton("Edit phase", "edit-phase", phase.id);
        var assignGroup = createButton("Assign group", "assign-phase", phase.id);
        var removePhase = createButton("Remove phase", "delete-phase", phase.id);
        removePhase.classList.add("con-btn-danger");
        assignGroup.disabled = phaseTasks.length === 0;
        var completeGroup = createButton(phaseComplete ? "Reopen group" : "Complete group", "complete-phase", phase.id);
        completeGroup.disabled = phaseTasks.length === 0;
        actions.append(add, addGroup, assignGroup, completeGroup, edit, removePhase);
        head.dataset.phaseHeader = "true";
        head.tabIndex = 0;
        head.setAttribute("role", "group");
        head.setAttribute("aria-label", "Planning phase: " + phase.title);
        var phaseExpanded = planUi.expandedPhases.indexOf(String(phase.id)) !== -1;
        head.setAttribute("aria-expanded", String(phaseExpanded));
        head.append(phaseToggle, title, pct, track, actions);
        section.appendChild(head);
        var rootTasks = plan.activities.filter(function (item) { return String(item.phase_id || "") === String(phase.id) && !item.parent_id; }).sort(byOrder);
        var list = document.createElement("div");
        list.className = "con-plan-task-list" + (rootTasks.length ? " has-activities" : "");
        list.id = "con-plan-work-" + phase.id;
        list.hidden = !phaseExpanded;
        head.setAttribute("aria-controls", list.id);
        phaseToggle.setAttribute("aria-expanded", String(phaseExpanded));
        phaseToggle.setAttribute("aria-label", (phaseExpanded ? "Collapse " : "Expand ") + phase.title);
        phaseToggle.setAttribute("aria-controls", list.id);
        rootTasks.forEach(function (item, index) {
          var taskNode = renderTask(item, 0, index);
          taskNode.classList.add("is-phase-child");
          if (index === rootTasks.length - 1) taskNode.classList.add("is-last-phase-child");
          list.appendChild(taskNode);
        });
        if (!rootTasks.length) {
          var noTasks = document.createElement("p");
          noTasks.className = "con-side-empty";
          noTasks.textContent = "No activities in this phase yet.";
          list.appendChild(noTasks);
        }
        section.appendChild(list);
        tree.appendChild(section);
      });
      plan.activities.filter(function (item) { return !item.phase_id && !item.parent_id; }).sort(byOrder).forEach(function (item, index) {
        tree.appendChild(renderTask(item, 0, index));
      });
    }

    function renderTask(task, depth, siblingIndex) {
      var children = plan.activities.filter(function (item) { return item.parent_id === task.id; }).sort(byOrder);
      var row = document.createElement("div");
      row.className = "con-plan-task" + (depth === 0 ? " is-root" : "") + (task.is_group ? " is-activity-group" : "") + (task.status === "completed" ? " is-completed" : task.status === "blocked" ? " is-blocked" : "") + (siblingIndex % 2 ? " is-odd" : " is-even");
      if (children.length) row.classList.add("has-children");
      row.dataset.taskId = task.id;
      row.dataset.depth = depth;
      row.draggable = true;
      var card = document.createElement("div");
      card.className = "con-plan-task-card";
      var main = document.createElement("div");
      main.className = "con-plan-task-main";
      if (children.length) { main.dataset.taskToggleRow = "true"; main.tabIndex = 0; main.setAttribute("aria-expanded", "false"); }
      var toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "con-tree-toggle";
      toggle.classList.toggle("is-leaf", !children.length);
      toggle.disabled = !children.length;
      toggle.setAttribute("aria-label", children.length ? "Expand subtasks" : "Activity");
      if (children.length) toggle.setAttribute("aria-expanded", "false");
      toggle.dataset.planAction = "toggle-children";
      var name = document.createElement("strong");
      name.textContent = task.title;
      var status = document.createElement("span");
      status.className = "con-plan-status";
      var overdue = task.status !== "completed" && task.due_date && task.due_date < new Date().toISOString().slice(0, 10);
      status.textContent = overdue ? "overdue" : task.status.replace(/_/g, " ");
      if (overdue) status.classList.add("is-overdue");
      var pct = document.createElement("span");
      pct.className = "con-plan-percent";
      pct.textContent = task.status === "completed" ? "100%" : Math.round(Number(task.progress || 0)) + "%";
      main.append(toggle, name, status, pct);
      if (task.assigned_to) { var assigned = document.createElement("span"); assigned.className = "con-plan-assigned-name"; assigned.textContent = "Assigned: " + task.assigned_to; main.appendChild(assigned); }
      var actions = document.createElement("div");
      actions.className = "con-plan-actions";
      var moveUp = createButton(String.fromCharCode(8593), "move-up", task.id);
      moveUp.setAttribute("aria-label", "Move " + task.title + " up");
      var moveDown = createButton(String.fromCharCode(8595), "move-down", task.id);
      moveDown.setAttribute("aria-label", "Move " + task.title + " down");
      actions.append(moveUp, moveDown, createButton("Edit", "edit-task", task.id));
      if (task.is_group) {
        var addGroupActivity = createButton("Add activity", "add-child", task.id);
        var addNestedGroup = createButton("Add group", "add-child-group", task.id);
        var assignActivityGroup = createButton("Assign group", "assign-task-group", task.id);
        var completeActivityGroup = createButton(task.status === "completed" ? "Reopen group" : "Complete group", "complete-task-group", task.id);
        actions.append(addGroupActivity, addNestedGroup, assignActivityGroup, completeActivityGroup);
      } else {
        actions.append(
          createButton(task.assigned_to ? "Reassign" : "Assign", "assign-employee", task.id),
          createButton(task.status === "completed" ? "Reopen" : "Complete", "complete-task", task.id),
          createButton("Subtask", "add-child", task.id)
        );
      }
      actions.append(createButton("Duplicate", "duplicate-task", task.id), createButton("Remove", "delete-task", task.id));
      if (task.assigned_employee_id && String(task.assigned_employment_type || "").toLowerCase() === "contract") {
        var paid = Boolean(task.compensation_payment_id);
        var compensate = createButton(paid ? "Paid" : "Contracts & payment", "pay-contract", task.id);
        compensate.disabled = false;
        compensate.classList.add("con-contract-payment");
        actions.appendChild(compensate);
      }
      card.append(main, actions);
      row.appendChild(card);
      if (children.length) {
        var childList = document.createElement("div");
        childList.className = "con-plan-children";
        var taskExpanded = planUi.expandedTasks.indexOf(String(task.id)) !== -1;
        childList.hidden = !taskExpanded;
        toggle.setAttribute("aria-expanded", String(taskExpanded));
        main.setAttribute("aria-expanded", String(taskExpanded));
        children.forEach(function (child, index) {
          var childNode = renderTask(child, depth + 1, index);
          childNode.classList.add("is-nested-child");
          if (index === children.length - 1) childNode.classList.add("is-last-nested-child");
          childList.appendChild(childNode);
        });
        row.appendChild(childList);
      }
      return row;
    }

    function renderSchedule() {
      var body = workspace.querySelector("[data-schedule-rows]");
      if (!body) return;
      body.replaceChildren();
      plan.activities.filter(function (item) { return !item.is_group; }).slice().sort(function (a, b) { return (a.start_date || "9999").localeCompare(b.start_date || "9999") || byOrder(a, b); }).forEach(function (item) {
        var phase = plan.phases.find(function (record) { return record.id === item.phase_id; });
        var row = document.createElement("tr");
        row.dataset.scheduleId = item.id;
        var title = document.createElement("td"); title.textContent = item.title;
        var phaseCell = document.createElement("td"); phaseCell.textContent = phase ? phase.title : "Unassigned";
        var startCell = document.createElement("td");
        var start = document.createElement("input"); start.type = "date"; start.value = item.start_date || ""; start.dataset.scheduleField = "start_date"; startCell.appendChild(start);
        var finishCell = document.createElement("td");
        var finish = document.createElement("input"); finish.type = "date"; finish.value = item.due_date || ""; finish.dataset.scheduleField = "due_date"; finishCell.appendChild(finish);
        var progressCell = document.createElement("td"); progressCell.textContent = item.status === "completed" ? "100%" : Math.round(Number(item.progress || 0)) + "%";
        row.append(title, phaseCell, startCell, finishCell, progressCell);
        body.appendChild(row);
      });
    }

    function renderMilestones() {
      var list = workspace.querySelector("[data-milestone-list]");
      if (!list) return;
      list.replaceChildren();
      plan.milestones.slice().sort(byOrder).forEach(function (item) {
        var row = document.createElement("div"); row.className = "con-milestone-row";
        var title = document.createElement("strong"); title.textContent = item.title;
        var progress = document.createElement("span"); progress.textContent = Math.round(Number(item.progress || 0)) + "%";
        var target = document.createElement("input"); target.type = "date"; target.value = item.target_date || ""; target.setAttribute("aria-label", "Target date for " + item.title); target.dataset.milestoneId = item.id;
        var status = document.createElement("span"); status.className = "con-plan-status"; status.textContent = item.status.replace(/_/g, " ");
        var edit = createButton("Edit", "edit-milestone", item.id);
        var remove = createButton("Remove", "delete-milestone", item.id);
        row.append(title, progress, target, status, edit, remove); list.appendChild(row);
      });
      if (!plan.milestones.length) {
        var empty = document.createElement("p"); empty.className = "con-side-empty"; empty.textContent = "Milestones are created with the baseline plan."; list.appendChild(empty);
      }
    }

    function byOrder(a, b) { return Number(a.order || 0) - Number(b.order || 0); }

    function descendantActivities(parentId) {
      var found = [];
      var pending = [String(parentId)];
      while (pending.length) {
        var currentId = pending.pop();
        plan.activities.filter(function (item) { return String(item.parent_id || "") === currentId; }).forEach(function (child) {
          if (found.some(function (item) { return String(item.id) === String(child.id); })) return;
          found.push(child);
          pending.push(String(child.id));
        });
      }
      return found;
    }

    function openPlanRecord(type, record, phaseId, parentId, isGroup) {
      var form = root.querySelector('[data-form="site-record"]');
      if (!form) return;
      form.reset();
      form.dataset.recordType = type;
      form.dataset.recordId = record ? record.id : "";
      form.dataset.planGroup = String(type === "tasks" && (record ? record.is_group : !!isGroup));
      form.querySelectorAll("[data-planning-field]").forEach(function (field) { field.classList.toggle("con-hidden", type !== "tasks"); });
      form.querySelectorAll("[data-milestone-field]").forEach(function (field) { field.classList.toggle("con-hidden", type !== "milestones"); });
      form.querySelectorAll("[data-phase-field]").forEach(function (field) { field.classList.toggle("con-hidden", type !== "phases"); });
      form.querySelectorAll("[data-template-settings-field]").forEach(function (field) { field.classList.toggle("con-hidden", type !== "tasks" && type !== "phases"); });
      form.querySelectorAll("[data-inherit-settings-field]").forEach(function (field) { field.classList.toggle("con-hidden", type !== "tasks"); });
      var title = root.querySelector("#con-record-title");
      if (title) title.textContent = (record ? "Edit " : "Add ") + (type === "tasks" ? (isGroup && !record ? "activity group" : "activity") : type === "milestones" ? "milestone" : "phase");
      form.elements.title.value = record ? record.title : "";
      form.elements.status.value = record ? record.status : (type === "tasks" || type === "phases" || type === "milestones" ? "planned" : "open");
      if (type === "tasks" || type === "phases") {
        var localSettings = record && record.settings && typeof record.settings === "object" ? record.settings : {};
        form.elements.template_settings.value = Object.keys(localSettings).map(function (key) { return key + " = " + String(localSettings[key] == null ? "" : localSettings[key]); }).join("\n");
        if (type === "tasks") {
          form.elements.inherit_settings.checked = !record || record.inherit_settings !== false;
          var inherited = {};
          if (record && record.effective_settings) {
            inherited = Object.assign({}, record.effective_settings);
          } else if (parentId) {
            var parentActivity = plan.activities.find(function (item) { return String(item.id) === String(parentId); });
            if (parentActivity && parentActivity.effective_settings) inherited = Object.assign({}, parentActivity.effective_settings);
          } else {
            var parentPhase = plan.phases.find(function (item) { return String(item.id) === String(record ? record.phase_id : phaseId || "") ; });
            if (parentPhase && parentPhase.effective_settings) inherited = Object.assign({}, parentPhase.effective_settings);
          }
          Object.keys(localSettings).forEach(function (key) { delete inherited[key]; });
          var inheritedText = Object.keys(inherited).map(function (key) { return key + " = " + String(inherited[key] == null ? "" : inherited[key]); }).join("; ");
          var settingsHelp = form.querySelector("[data-template-settings-help]");
          if (settingsHelp) settingsHelp.textContent = inheritedText
            ? "Inherited settings: " + inheritedText + ". Add overrides below; they do not change the parent."
            : "No inherited settings. Add key = value overrides; they apply only here and to descendants that inherit.";
        }
      }
      if (type === "phases") {
        var phasePosition = record ? plan.phases.slice().sort(byOrder).findIndex(function (phase) { return String(phase.id) === String(record.id); }) + 1 : "last";
        form.elements.phase_position.value = String(phasePosition || "last");
      }
      if (type === "tasks") {
        var selectedPhase = record ? record.phase_id : phaseId;
        form.elements.phase_id.value = selectedPhase || "";
        function setParentOptions(selectedParent) {
          var possibleParents = plan.activities.filter(function (item) {
            if (String(item.phase_id || "") !== String(form.elements.phase_id.value || "") || (record && item.id === record.id)) return false;
            var ancestorId = item.parent_id;
            while (ancestorId) {
              if (record && ancestorId === record.id) return false;
              var ancestor = plan.activities.find(function (candidate) { return candidate.id === ancestorId; });
              ancestorId = ancestor && ancestor.parent_id;
            }
            return true;
          });
          populatePlanSelect(form.elements.parent_id, possibleParents, selectedParent, "None");
        }
        setParentOptions(record ? record.parent_id : parentId);
        form.elements.start_date.value = record ? record.start_date || "" : "";
        form.elements.due_date.value = record ? record.due_date || "" : "";
        form.elements.duration.value = record ? record.duration || "" : "";
        form.elements.progress.value = record ? record.progress || 0 : 0;
        populatePlanSelect(form.elements.dependencies, plan.activities.filter(function (item) { return !record || item.id !== record.id; }), record ? record.dependencies || [] : [], "No dependency");
        form.elements.assigned_to.value = record ? record.assigned_to || "" : "";
        form.elements.assigned_employee_id.value = record ? record.assigned_employee_id || "" : "";
        form.elements.assigned_employment_type.value = record ? record.assigned_employment_type || "" : "";
        form.elements.contract_amount.value = record ? record.contract_amount || "" : "";
        form.elements.contract_amount_display.value = record ? record.contract_amount || "" : "";
        var contractAmountField = form.querySelector("[data-contract-activity-amount-field]");
        if (contractAmountField) contractAmountField.classList.toggle("con-hidden", String(form.elements.assigned_employment_type.value || "").toLowerCase() !== "contract");
        form.elements.description.value = record ? record.description || "" : "";
      } else {
        form.elements.due_date.value = record ? record.target_date || record.due_date || "" : "";
        form.elements.description.value = record ? record.description || "" : "";
        if (type === "milestones") populatePlanSelect(form.elements.milestone_phase_id, plan.phases, record ? record.phase_id : "", "No linked phase");
      }
      var save = form.querySelector("[data-submit-record]");
      if (save) save.textContent = record ? "Save changes" : "Save record";
      openModal(root, "site-record");
    }

    function populatePlanSelect(select, items, selected, emptyLabel) {
      if (!select) return;
      select.replaceChildren();
      if (!select.multiple) { var empty = document.createElement("option"); empty.value = ""; empty.textContent = emptyLabel; select.appendChild(empty); }
      items.forEach(function (item) {
        var option = document.createElement("option"); option.value = item.id; option.textContent = item.title;
        option.selected = Array.isArray(selected) ? selected.indexOf(item.id) !== -1 : item.id === selected;
        select.appendChild(option);
      });
    }

    var employeeModuleId = "";
    var constructionUnits = [];
    var assignmentTask = null;
    var assignmentTarget = "row";
    var selectedAssignmentPerson = null;

    function employeeApiRequest(path, method, body) {
      var options = { method: method || "GET", headers: { Accept: "application/json" } };
      if (body) { options.headers["Content-Type"] = "application/json"; options.body = JSON.stringify(body); }
      return fetch("/employees/api" + path, options).then(function (response) {
        return response.json().catch(function () { return {}; }).then(function (result) {
          if (!response.ok || result.status !== "success") throw new Error(result.message || "Could not load employee information.");
          return result.data;
        });
      });
    }

    function setUnitOptions(select, firstLabel, selectedValue) {
      if (!select) return;
      select.replaceChildren();
      var first = document.createElement("option"); first.value = ""; first.textContent = firstLabel; select.appendChild(first);
      constructionUnits.forEach(function (unit) { var option = document.createElement("option"); option.value = unit.id; option.textContent = unit.name; select.appendChild(option); });
      if (selectedValue !== undefined) select.value = String(selectedValue || "");
    }

    function loadEmployeePickerData() {
      return Promise.all([employeeApiRequest("/modules"), employeeApiRequest("/meta")]).then(function (results) {
        var module = (results[0] || []).find(function (item) { return String(item.name).toLowerCase() === "construction"; });
        if (!module) throw new Error("Construction is not enabled for employee assignments.");
        employeeModuleId = module.id;
        return Promise.all([employeeApiRequest("/modules/" + encodeURIComponent(module.id) + "/units"), Promise.resolve(results[1])]);
      }).then(function (results) {
        constructionUnits = results[0] || [];
        var currentUnit = constructionUnits.find(function (unit) { return unit.name.toLowerCase() === String(root.dataset.siteName || "").toLowerCase(); });
        var selectedUnitId = preferredEmployeeId ? (preferredEmployeeUnitId || "") : (currentUnit && currentUnit.id);
        setUnitOptions(root.querySelector("[data-employee-unit-filter]"), "All construction sites", selectedUnitId);
        var typeSelect = root.querySelector("[data-employee-type-filter]");
        var typeValues = results[1].employment_types || [];
        if (typeSelect) {
          var selectedType = typeSelect.value;
          typeSelect.replaceChildren();
          var allTypes = document.createElement("option"); allTypes.value = ""; allTypes.textContent = "All types"; typeSelect.appendChild(allTypes);
          typeValues.forEach(function (value) { var option = document.createElement("option"); option.value = value; option.textContent = value; typeSelect.appendChild(option); });
          typeSelect.value = selectedType;
        }
        return loadEmployeePickerList();
      });
    }

    function loadEmployeePickerList() {
      if (!employeeModuleId) return Promise.resolve();
      var params = new URLSearchParams();
      params.set("module_id", employeeModuleId);
      var unit = root.querySelector("[data-employee-unit-filter]");
      var employmentType = root.querySelector("[data-employee-type-filter]");
      var search = root.querySelector("[data-employee-search]");
      if (unit && unit.value) params.set("unit_id", unit.value);
      if (employmentType && employmentType.value) params.set("employment_type", employmentType.value);
      if (search && search.value.trim()) params.set("q", search.value.trim());
      var list = root.querySelector("[data-employee-pick-list]");
      if (list) list.textContent = "Loading employees…";
      return employeeApiRequest("/people?" + params.toString()).then(function (people) {
        if (!list) return;
        list.replaceChildren();
        if (!people.length) { var empty = document.createElement("p"); empty.className = "con-side-empty"; empty.textContent = "No active construction employees match these filters."; list.appendChild(empty); return; }
        people.forEach(function (person) {
          var button = document.createElement("button"); button.type = "button"; button.className = "con-employee-pick"; button.dataset.employeeId = person.id; button.setAttribute("role", "option");
          var name = document.createElement("strong"); name.textContent = person.name;
          var detail = document.createElement("span"); detail.textContent = [person.unit_name || "No site", person.role || "Employee", person.employment_type || ""].filter(Boolean).join(" · ");
          button.append(name, detail); list.appendChild(button);
        });
        if (preferredEmployeeId) {
          var preferred = list.querySelector('[data-employee-id="' + String(preferredEmployeeId) + '"]');
          if (preferred) { preferred.classList.add("is-preferred"); preferred.scrollIntoView({ block: "nearest" }); }
        }
      });
    }

    function openEmployeePicker(task, target, highlightId, unitId) {
      assignmentTask = task;
      assignmentTarget = target;
      selectedAssignmentPerson = null;
      var amountPanel = root.querySelector("[data-contract-amount-panel]");
      if (amountPanel) amountPanel.classList.add("con-hidden");
      preferredEmployeeId = highlightId ? String(highlightId) : "";
      preferredEmployeeUnitId = unitId ? String(unitId) : "";
      var newEmployeeButton = root.querySelector('[data-action="create-employee-in-directory"]');
      if (newEmployeeButton) newEmployeeButton.dataset.employeeTarget = target;
      openModal(root, "assign-employee");
      loadEmployeePickerData().catch(function (error) {
        var list = root.querySelector("[data-employee-pick-list]");
        if (list) list.textContent = error.message || "Could not load Construction employees.";
        showToast(root, error.message);
      });
    }

    function prepareEmployeeAssignment(person) {
      if (!person || String(person.employment_type || "").toLowerCase() !== "contract") {
        return saveTaskAssignee(person);
      }

      selectedAssignmentPerson = person;
      var panel = root.querySelector("[data-contract-amount-panel]");
      var amountInput = root.querySelector("[data-contract-amount]");
      var help = root.querySelector("[data-contract-amount-help]");
      if (!panel || !amountInput || !help) {
        showToast(root, "The contract amount prompt is unavailable.");
        return;
      }

      var defaultAmount = Number(person.payment_amount || 0);
      amountInput.value = defaultAmount > 0 ? defaultAmount.toFixed(2) : "";
      help.textContent = defaultAmount > 0
        ? person.name + " has a saved default contract amount of KES " + defaultAmount.toFixed(2) +
          ". Use it for this activity, or change it here to override the employee default."
        : person.name + " has no saved default contract amount. Enter the amount for this activity to continue.";
      panel.classList.remove("con-hidden");
      amountInput.focus();
    }

    function confirmContractAssignment() {
      var amountInput = root.querySelector("[data-contract-amount]");
      var contractAmount = Number(amountInput && amountInput.value);
      if (!selectedAssignmentPerson || !Number.isFinite(contractAmount) || contractAmount <= 0) {
        showToast(root, "Enter a contract amount greater than zero for this activity.");
        return;
      }
      saveTaskAssignee(selectedAssignmentPerson, contractAmount);
    }

    function resumeEmployeeDirectoryAssignment() {
      var context = window.__constructionEmployeeAssignment;
      if (!context) {
        try { context = JSON.parse(window.sessionStorage.getItem("constructionEmployeeAssignment") || "null"); }
        catch (error) { context = null; }
      }
      if (!context || String(context.siteId) !== String(siteId)) return;
      window.__constructionEmployeeAssignment = null;
      window.sessionStorage.removeItem("constructionEmployeeAssignment");
      var planningTab = root.querySelector('.con-site-nav-item[data-section="planning"]');
      if (context.target !== "site-foreman" && context.target !== "site-foreman-edit" && planningTab && !planningTab.disabled) planningTab.click();
      if (context.target === "site-foreman" && context.fields) {
        var configPanel = root.querySelector("[data-site-configuration]");
        var configForm = root.querySelector("[data-site-configuration-form]");
        if (configPanel) configPanel.hidden = false;
        if (configForm) {
          configForm.hidden = false;
          var intro = configPanel && configPanel.querySelector("[data-setup-intro]");
          if (intro) intro.hidden = true;
        }
        if (configForm) Object.keys(context.fields).forEach(function (name) {
          if (configForm.elements[name]) configForm.elements[name].value = context.fields[name];
        });
      }
      if (context.target === "site-foreman-edit" && context.fields) {
        var profileForm = root.querySelector("[data-project-profile-form]");
        if (profileForm) Object.keys(context.fields).forEach(function (name) { if (profileForm.elements[name]) profileForm.elements[name].value = context.fields[name]; });
        setProjectProfileDialog(root, true);
      }
      var task = context.target === "site-foreman" || context.target === "site-foreman-edit" ? null : context.taskId
        ? (context.target === "phase"
          ? plan.phases.find(function (item) { return String(item.id) === String(context.taskId); })
          : plan.activities.find(function (item) { return String(item.id) === String(context.taskId); }))
        : null;
      if (context.target === "edit") {
        openPlanRecord("tasks", task, context.phaseId, context.parentId);
        var form = root.querySelector('[data-form="site-record"]');
        if (form && context.fields) {
          Object.keys(context.fields).forEach(function (name) {
            var control = form.elements[name];
            if (!control) return;
            var value = context.fields[name];
            if (control instanceof RadioNodeList) control = control[0];
            if (!control) return;
            if (control.multiple && Array.isArray(value)) {
              Array.prototype.forEach.call(control.options, function (option) { option.selected = value.indexOf(option.value) !== -1; });
            } else control.value = value == null ? "" : value;
          });
        }
      }
      openEmployeePicker(task, context.target || "row", context.employeeId, context.employeeUnitId);
    }

    function beginEmployeeDirectoryAdd() {
      var task = assignmentTask;
      var form = root.querySelector('[data-form="site-record"]');
      var siteUnit = constructionUnits.find(function (unit) { return unit.name.toLowerCase() === String(root.dataset.siteName || "").toLowerCase(); });
      var fields = {};
      if (assignmentTarget === "edit" && form) {
        Array.prototype.forEach.call(form.elements, function (control) {
          if (!control.name) return;
          fields[control.name] = control.multiple
            ? Array.prototype.filter.call(control.options, function (option) { return option.selected; }).map(function (option) { return option.value; })
            : control.value;
        });
      }
      if (assignmentTarget === "site-foreman") {
        var configForm = root.querySelector("[data-site-configuration-form]");
        if (configForm) Array.prototype.forEach.call(configForm.elements, function (control) {
          if (control.name) fields[control.name] = control.value;
        });
      }
      if (assignmentTarget === "site-foreman-edit") {
        var profileForm = root.querySelector("[data-project-profile-form]");
        if (profileForm) Array.prototype.forEach.call(profileForm.elements, function (control) {
          if (control.name) fields[control.name] = control.value;
        });
      }
      var context = {
        siteId: siteId,
        siteName: root.dataset.siteName || "",
        returnPage: "home",
        unitId: siteUnit ? siteUnit.id : "",
        taskId: task ? task.id : "",
        target: assignmentTarget,
        phaseId: form && form.elements.phase_id ? form.elements.phase_id.value : "",
        parentId: form && form.elements.parent_id ? form.elements.parent_id.value : "",
        fields: fields
      };
      window.__constructionEmployeeAssignment = context;
      try { window.sessionStorage.setItem("constructionEmployeeAssignment", JSON.stringify(context)); } catch (error) { }
      closeModalEl(root.querySelector('[data-modal="assign-employee"]'));
      goToPeopleModule(root, "construction_add=1");
    }

    function saveTaskAssignee(person, contractAmount) {
      if (assignmentTarget === "site-foreman") {
        var setupForm = root.querySelector("[data-site-configuration-form]");
        if (setupForm) {
          setupForm.elements.foreman_employee_id.value = person ? person.id : "";
          var name = root.querySelector("[data-foreman-name]");
          if (name) name.textContent = person ? person.name : "No foreman selected";
          var clear = root.querySelector('[data-action="clear-site-foreman"]');
          if (clear) clear.hidden = !person;
        }
        closeModalEl(root.querySelector('[data-modal="assign-employee"]'));
        return Promise.resolve();
      }
      if (assignmentTarget === "site-foreman-edit") {
        var profileForm = root.querySelector("[data-project-profile-form]");
        if (profileForm) {
          profileForm.elements.foreman_employee_id.value = person ? person.id : "";
          var label = root.querySelector("[data-profile-foreman-name]"); if (label) label.textContent = person ? person.name : "No foreman selected";
          var clear = root.querySelector('[data-action="clear-site-foreman-edit"]'); if (clear) clear.hidden = !person;
        }
        closeModalEl(root.querySelector('[data-modal="assign-employee"]'));
        return Promise.resolve();
      }
      if (assignmentTarget === "edit") {
        var form = root.querySelector('[data-form="site-record"]');
        if (form) {
          form.elements.assigned_to.value = person ? person.name : "";
          form.elements.assigned_employee_id.value = person ? person.id : "";
          form.elements.assigned_employment_type.value = person ? person.employment_type : "";
          form.elements.contract_amount.value = person && String(person.employment_type || "").toLowerCase() === "contract"
            ? Number(contractAmount || person.payment_amount || 0)
            : "";
          form.elements.contract_amount_display.value = form.elements.contract_amount.value;
          var contractAmountField = form.querySelector("[data-contract-activity-amount-field]");
          if (contractAmountField) contractAmountField.classList.toggle("con-hidden", !form.elements.contract_amount.value);
        }
        selectedAssignmentPerson = null;
        closeModalEl(root.querySelector('[data-modal="assign-employee"]'));
        return Promise.resolve();
      }
      if (!assignmentTask) return Promise.resolve();
      var changes = {
        assigned_employee_id: person ? person.id : "",
        assigned_to: person ? person.name : "",
        assigned_employment_type: person ? person.employment_type : "",
        contract_amount: person && String(person.employment_type || "").toLowerCase() === "contract"
          ? Number(contractAmount || person.payment_amount || 0)
          : ""
      };
      if (assignmentTarget === "phase" || assignmentTarget === "task-group") {
        var groupTasks = assignmentTarget === "phase"
          ? plan.activities.filter(function (item) { return String(item.phase_id) === String(assignmentTask.id); })
          : [assignmentTask].concat(descendantActivities(assignmentTask.id));
        if (!groupTasks.length) { closeModalEl(root.querySelector('[data-modal="assign-employee"]')); return Promise.resolve(); }
        return Promise.all(groupTasks.map(function (item) {
          return apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/tasks/" + encodeURIComponent(item.id), "PATCH", changes);
        })).then(function () {
          selectedAssignmentPerson = null;
          closeModalEl(root.querySelector('[data-modal="assign-employee"]'));
          setExpanded("expandedPhases", assignmentTarget === "phase" ? assignmentTask.id : assignmentTask.phase_id, true);
          if (assignmentTarget === "task-group") setExpanded("expandedTasks", assignmentTask.id, true);
          return refreshPlanning();
        }).catch(function (error) { showToast(root, error.message); });
      }
      return apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/tasks/" + encodeURIComponent(assignmentTask.id), "PATCH", changes)
        .then(function () { selectedAssignmentPerson = null; closeModalEl(root.querySelector('[data-modal="assign-employee"]')); return refreshPlanning(); })
        .catch(function (error) { showToast(root, error.message); });
    }

    function compensateContractTask(task) {
      if (!task.assigned_employee_id || String(task.assigned_employment_type).toLowerCase() !== "contract") return;
      var constructionRoot = root.closest('[data-module="construction"]');
      var siteId = constructionRoot && constructionRoot.dataset.siteId;
      var activePanel = constructionRoot && constructionRoot.querySelector(".con-site-panel-active");
      var peopleLink = document.querySelector('.sidebar_menu a[data-page="people"]');
      if (!siteId || typeof window.loadPage !== "function") {
        showToast(root, "Unable to open the employee payment page.");
        return;
      }
      var handoff = {
        employee_id: task.assigned_employee_id,
        activity_id: task.id,
        return_url: "/construction/site/" + encodeURIComponent(siteId),
        return_section: activePanel ? activePanel.dataset.panel : "planning",
        return_page: "home"
      };
      window.sessionStorage.setItem("constructionPaymentHandoff", JSON.stringify(handoff));
      window.loadPage("/employees/?module=Construction", peopleLink, "employees");
    }

    onClick(root, '[data-action="open-employee-picker"]', function () {
      var form = root.querySelector('[data-form="site-record"]');
      if (!form || form.dataset.recordType !== "tasks") return;
      var task = plan.activities.find(function (item) { return item.id === form.dataset.recordId; }) || null;
      openEmployeePicker(task, "edit");
    });
    root.addEventListener("construction:choose-foreman", function () { openEmployeePicker(null, "site-foreman"); });
    root.addEventListener("construction:choose-foreman-edit", function () {
      var form = root.querySelector("[data-project-profile-form]");
      openEmployeePicker(null, "site-foreman-edit", form && form.elements.foreman_employee_id.value);
    });
    onClick(root, "[data-employee-id]", function (button) {
      var personId = button.dataset.employeeId;
      employeeApiRequest("/people/" + encodeURIComponent(personId)).then(prepareEmployeeAssignment).catch(function (error) { showToast(root, error.message); });
    });
    onClick(root, '[data-action="confirm-contract-assignment"]', confirmContractAssignment);
    onClick(root, '[data-action="cancel-contract-assignment"]', function () {
      selectedAssignmentPerson = null;
      var panel = root.querySelector("[data-contract-amount-panel]");
      if (panel) panel.classList.add("con-hidden");
    });
    onClick(root, '[data-action="unassign-employee"]', function () { saveTaskAssignee(null); });
    onClick(root, '[data-action="create-employee-in-directory"]', beginEmployeeDirectoryAdd);
    var pickerUnitFilter = root.querySelector("[data-employee-unit-filter]");
    var pickerTypeFilter = root.querySelector("[data-employee-type-filter]");
    if (pickerUnitFilter) pickerUnitFilter.addEventListener("change", function () { loadEmployeePickerList().catch(function (error) { showToast(root, error.message); }); });
    if (pickerTypeFilter) pickerTypeFilter.addEventListener("change", function () { loadEmployeePickerList().catch(function (error) { showToast(root, error.message); }); });
    var employeeSearchTimer = 0;
    var employeeSearch = root.querySelector("[data-employee-search]");
    if (employeeSearch) employeeSearch.addEventListener("input", function () {
      window.clearTimeout(employeeSearchTimer);
      employeeSearchTimer = window.setTimeout(function () { loadEmployeePickerList().catch(function (error) { showToast(root, error.message); }); }, 250);
    });
    function refreshPlanning(focus) {
      if (focus) {
        if (focus.phaseId) setExpanded("expandedPhases", focus.phaseId, true);
        if (focus.parentId) setExpanded("expandedTasks", focus.parentId, true);
        if (focus.isGroup && focus.taskId) setExpanded("expandedTasks", focus.taskId, true);
        if (focus.taskId || focus.phaseId) planUi.view = "activities";
        savePlanUi();
      }
      return loadPlan().then(function () {
        if (!focus || !focus.taskId) return;
        var row = Array.prototype.find.call(workspace.querySelectorAll("[data-task-id]"), function (item) { return String(item.dataset.taskId) === String(focus.taskId); });
        if (row && row.scrollIntoView) row.scrollIntoView({ behavior: "smooth", block: "center" });
      });
    }
    root._refreshConstructionPlan = refreshPlanning;

    onClick(workspace, '[data-action="add-phase"]', function () { openPlanRecord("phases"); });
    onClick(workspace, '[data-action="add-milestone"]', function () { openPlanRecord("milestones"); });
    onClick(workspace, '[data-plan-action]', function (button, evt) {
      evt.preventDefault(); evt.stopPropagation();
      var action = button.dataset.planAction;
      var item = plan.activities.find(function (record) { return record.id === button.dataset.planId; });
      var phaseItem = plan.phases.find(function (record) { return String(record.id) === String(button.dataset.planId); });
      if (action === "add-in-phase") return openPlanRecord("tasks", null, button.dataset.planId, null);
      if (action === "add-group-in-phase") return openPlanRecord("tasks", null, button.dataset.planId, null, true);
      if (action === "assign-phase" && phaseItem) return openEmployeePicker(phaseItem, "phase");
      if (action === "complete-phase" && phaseItem) {
        var phaseTasks = plan.activities.filter(function (record) { return String(record.phase_id) === String(phaseItem.id); });
        if (!phaseTasks.length) return;
        var reopenPhase = phaseTasks.every(function (record) { return record.status === "completed"; });
        var phaseChanges = reopenPhase ? { status: "planned", progress: 0 } : { status: "completed", progress: 100 };
        if (!window.confirm((reopenPhase ? "Reopen" : "Mark complete") + " all " + phaseTasks.length + " activities in " + phaseItem.title + "?")) return;
        return Promise.all(phaseTasks.map(function (record) {
          return apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/tasks/" + encodeURIComponent(record.id), "PATCH", phaseChanges);
        })).then(function () { return refreshPlanning({ phaseId: phaseItem.id }); })
          .then(function () { showToast(root, reopenPhase ? "All activities in " + phaseItem.title + " were reopened." : "All activities in " + phaseItem.title + " are complete."); })
          .catch(function (error) { showToast(root, error.message || "Could not complete the activity group."); });
      }
      if (action === "assign-task-group" && item && item.is_group) return openEmployeePicker(item, "task-group");
      if (action === "complete-task-group" && item && item.is_group) {
        var groupedTasks = [item].concat(descendantActivities(item.id));
        var reopenGroup = groupedTasks.every(function (record) { return record.status === "completed"; });
        var groupChanges = reopenGroup ? { status: "planned", progress: 0 } : { status: "completed", progress: 100 };
        if (!window.confirm((reopenGroup ? "Reopen" : "Complete") + " this activity group and its " + Math.max(0, groupedTasks.length - 1) + " child activities?")) return;
        return Promise.all(groupedTasks.map(function (record) {
          return apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/tasks/" + encodeURIComponent(record.id), "PATCH", groupChanges);
        })).then(function () { return refreshPlanning({ phaseId: item.phase_id, taskId: item.id, isGroup: true }); })
          .then(function () { showToast(root, reopenGroup ? "The activity group was reopened." : "The activity group is complete."); })
          .catch(function (error) { showToast(root, error.message || "Could not complete the activity group."); });
      }
      if (action === "add-child") return openPlanRecord("tasks", null, item && item.phase_id, item && item.id);
      if (action === "add-child-group") return openPlanRecord("tasks", null, item && item.phase_id, item && item.id, true);
      if (action === "edit-task" && item) return openPlanRecord("tasks", item);
      if (action === "assign-employee" && item) return openEmployeePicker(item, "row");
      if (action === "pay-contract" && item) return compensateContractTask(item);
      if ((action === "move-up" || action === "move-down") && item) {
        var ordered = plan.activities.filter(function (record) { return record.phase_id === item.phase_id && record.parent_id === item.parent_id; }).sort(byOrder);
        var oldIndex = ordered.indexOf(item);
        var newIndex = oldIndex + (action === "move-up" ? -1 : 1);
        if (newIndex < 0 || newIndex >= ordered.length) return;
        ordered.splice(newIndex, 0, ordered.splice(oldIndex, 1)[0]);
        return Promise.all(ordered.map(function (record, index) {
          return apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/tasks/" + encodeURIComponent(record.id), "PATCH", { order: index });
        })).then(refreshPlanning).catch(function (error) { showToast(root, error.message); });
      }
      if (action === "edit-milestone") {
        var milestone = plan.milestones.find(function (record) { return record.id === button.dataset.planId; });
        if (milestone) openPlanRecord("milestones", milestone);
        return;
      }
      if (action === "complete-task" && item) {
        var taskChanges = item.status === "completed" ? { status: "planned", progress: 0 } : { status: "completed", progress: 100 };
        return apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/tasks/" + encodeURIComponent(item.id), "PATCH", taskChanges)
          .then(refreshPlanning).catch(function (error) { showToast(root, error.message); });
      }
      if (action === "duplicate-task" && item) {
        var copy = Object.assign({}, item, { id: undefined, title: item.title + " (copy)", status: "planned", progress: 0, order: Number(item.order || 0) + 1 });
        return apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/tasks", "POST", copy)
          .then(refreshPlanning).catch(function (error) { showToast(root, error.message); });
      }
      if (action === "edit-phase") {
        var phase = plan.phases.find(function (record) { return record.id === button.dataset.planId; });
        if (phase) openPlanRecord("phases", phase);
        return;
      }
      if (action === "delete-phase") {
        var phaseToDelete = plan.phases.find(function (record) { return String(record.id) === String(button.dataset.planId); });
        if (!phaseToDelete) return;
        var phaseActivityCount = plan.activities.filter(function (record) { return String(record.phase_id) === String(phaseToDelete.id); }).length;
        if (!window.confirm("Remove phase �" + phaseToDelete.title + "� and its " + phaseActivityCount + " activities from this project? Linked milestones will remain without a phase.")) return;
        return apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/phases/" + encodeURIComponent(phaseToDelete.id), "DELETE")
          .then(function () {
            setExpanded("expandedPhases", phaseToDelete.id, false);
            return refreshPlanning();
          })
          .then(function () { showToast(root, "Phase and its activities were removed from the project."); })
          .catch(function (error) { showToast(root, error.message || "Could not remove the phase."); });
      }
      if (action === "toggle-children") {
        var children = closest(button, ".con-plan-task").querySelector(".con-plan-children");
        if (children) { children.hidden = !children.hidden; setExpanded("expandedTasks", closest(button, ".con-plan-task").dataset.taskId, !children.hidden); button.setAttribute("aria-expanded", String(!children.hidden)); button.setAttribute("aria-label", children.hidden ? "Expand subtasks" : "Collapse subtasks"); var parentMain = closest(button, ".con-plan-task-main"); if (parentMain) parentMain.setAttribute("aria-expanded", String(!children.hidden)); }
        return;
      }
      if (action === "delete-task" || action === "delete-milestone") {
        if (!window.confirm("Remove this " + (action === "delete-task" ? "activity" : "milestone") + "?")) return;
        var type = action === "delete-task" ? "tasks" : "milestones";
        return apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/" + type + "/" + encodeURIComponent(button.dataset.planId), "DELETE")
          .then(refreshPlanning).catch(function (error) { showToast(root, error.message); });
      }
    });
    onClick(workspace, "[data-task-toggle-row]", function (main, evt) {
      if (evt.target.closest && evt.target.closest("button")) return;
      var toggleButton = main.querySelector('[data-plan-action="toggle-children"]');
      if (toggleButton && !toggleButton.disabled) toggleButton.click();
    });
    workspace.addEventListener("keydown", function (evt) {
      if (evt.target.matches && evt.target.matches("[data-task-toggle-row]") && (evt.key === "Enter" || evt.key === " ")) {
        evt.preventDefault();
        var toggleButton = evt.target.querySelector('[data-plan-action="toggle-children"]');
        if (toggleButton) toggleButton.click();
      }
    });

    onClick(workspace, "[data-phase-toggle]", function (button) {
      var section = closest(button, ".con-plan-phase");
      var tasks = section && section.querySelector(".con-plan-task-list");
      if (!tasks) return;
      tasks.hidden = !tasks.hidden;
      setExpanded("expandedPhases", section.dataset.phaseId, !tasks.hidden);
      button.setAttribute("aria-expanded", String(!tasks.hidden));
      button.setAttribute("aria-label", (tasks.hidden ? "Expand " : "Collapse ") + section.querySelector("h3").textContent);
      var phaseHead = closest(button, ".con-plan-phase-head");
      if (phaseHead) phaseHead.setAttribute("aria-expanded", String(!tasks.hidden));
    });

    onClick(workspace, "[data-phase-header]", function (head, evt) {
      if (evt.target.closest && evt.target.closest("button")) return;
      var toggle = head.querySelector("[data-phase-toggle]");
      if (toggle) toggle.click();
    });
    workspace.addEventListener("keydown", function (evt) {
      if (!evt.target.matches || !evt.target.matches("[data-phase-header]") || (evt.key !== "Enter" && evt.key !== " ")) return;
      evt.preventDefault();
      var toggle = evt.target.querySelector("[data-phase-toggle]");
      if (toggle) toggle.click();
    });

    onClick(workspace, "[data-plan-view]", function (button) {
      planUi.view = button.dataset.planView;
      savePlanUi();
      workspace.querySelectorAll("[data-plan-view]").forEach(function (tab) { var active = tab === button; tab.classList.toggle("is-active", active); tab.setAttribute("aria-selected", String(active)); });
      workspace.querySelectorAll("[data-plan-panel]").forEach(function (panel) { panel.classList.toggle("con-hidden", panel.dataset.planPanel !== button.dataset.planView); });
      if (button.dataset.planView === "drawing") window.requestAnimationFrame(renderRulers);
      if (button.dataset.planView === "resource-transactions") loadResourceHistory();
    });
    var resourceHistoryRefresh = workspace.querySelector("[data-resource-history-refresh]");
    if (resourceHistoryRefresh) resourceHistoryRefresh.addEventListener("click", loadResourceHistory);

    var setupForm = workspace.querySelector('[data-form="plan-setup"]');
    if (setupForm) setupForm.addEventListener("submit", function (evt) {
      evt.preventDefault();
      var data = Object.fromEntries(new FormData(setupForm).entries());
      data.project_type = plan.setup && plan.setup.project_type || root.dataset.projectType || "residential";
      var submit = setupForm.querySelector("[data-plan-generate]"); setBusy(submit, true, "Generating…");
      apiRequest("/sites/" + encodeURIComponent(siteId) + "/planning", "POST", data)
        .then(function (next) { plan = next; renderPlan(); showToast(root, "Baseline plan generated. You can edit every activity."); })
        .catch(function (error) { showToast(root, error.message || "Could not generate the baseline."); })
        .then(function () { setBusy(submit, false, "Generate baseline plan"); });
    });

    workspace.addEventListener("change", function (evt) {
      var scheduleRow = evt.target.closest && evt.target.closest("[data-schedule-id]");
      var milestoneId = evt.target.dataset.milestoneId;
      if (scheduleRow && evt.target.dataset.scheduleField) {
        var record = plan.activities.find(function (item) { return item.id === scheduleRow.dataset.scheduleId; });
        var changes = {}; changes[evt.target.dataset.scheduleField] = evt.target.value;
        if (record && evt.target.dataset.scheduleField === "start_date") {
          var predecessors = plan.activities.filter(function (item) { return (record.dependencies || []).indexOf(item.id) !== -1; });
          var blockedBy = predecessors.find(function (item) { return item.due_date && evt.target.value <= item.due_date; });
          if (blockedBy && !window.confirm("This activity starts before its dependency, “" + blockedBy.title + "”, is scheduled to finish. Save this override?")) {
            evt.target.value = record.start_date || "";
            return;
          }
        }
        if (record && changes.start_date && record.duration) {
          var startDate = new Date(changes.start_date + "T00:00:00Z");
          startDate.setDate(startDate.getDate() + Math.max(0, Number(record.duration) - 1));
          changes.due_date = startDate.toISOString().slice(0, 10);
        }
        if (record && changes.due_date) {
          var successors = plan.activities.filter(function (item) { return (item.dependencies || []).indexOf(record.id) !== -1; });
          var affected = successors.filter(function (item) { return item.start_date && item.start_date <= changes.due_date; });
          if (affected.length && !window.confirm("This date overlaps " + affected.length + (affected.length === 1 ? " dependent activity." : " dependent activities.") + " Save and review their dates?")) {
            evt.target.value = evt.target.dataset.scheduleField === "due_date" ? record.due_date || "" : record.start_date || "";
            return;
          }
        }
        apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/tasks/" + encodeURIComponent(scheduleRow.dataset.scheduleId), "PATCH", changes).then(refreshPlanning).catch(function (error) { showToast(root, error.message); });
      }
      if (milestoneId) apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/milestones/" + encodeURIComponent(milestoneId), "PATCH", { target_date: evt.target.value }).then(refreshPlanning).catch(function (error) { showToast(root, error.message); });
      var annotationVisible = evt.target.dataset.annotationVisible;
      if (annotationVisible) apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/annotations/" + encodeURIComponent(annotationVisible), "PATCH", { visible: evt.target.checked }).then(refreshDrawing).catch(function (error) { showToast(root, error.message); });
      var progressInput = evt.target.closest && evt.target.closest("[data-task-progress]");
      if (progressInput) {
        var value = Math.max(0, Math.min(100, Number(progressInput.value || 0)));
        apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/tasks/" + encodeURIComponent(progressInput.dataset.taskProgress), "PATCH", { progress: value, status: value === 100 ? "completed" : value > 0 ? "in_progress" : "planned" }).then(refreshPlanning).catch(function (error) { showToast(root, error.message); });
      }
    });

    workspace.addEventListener("dragstart", function (evt) {
      var task = evt.target.closest && evt.target.closest("[data-task-id]");
      if (!task) return;
      draggedTaskId = task.dataset.taskId;
      evt.dataTransfer.effectAllowed = "move";
      evt.dataTransfer.setData("text/plain", draggedTaskId);
    });
    workspace.addEventListener("dragover", function (evt) { if (evt.target.closest && evt.target.closest("[data-task-id]")) evt.preventDefault(); });
    workspace.addEventListener("drop", function (evt) {
      var target = evt.target.closest && evt.target.closest("[data-task-id]");
      if (!target || !draggedTaskId || target.dataset.taskId === draggedTaskId) return;
      evt.preventDefault();
      var dragged = plan.activities.find(function (item) { return item.id === draggedTaskId; });
      var droppedOn = plan.activities.find(function (item) { return item.id === target.dataset.taskId; });
      if (!dragged || !droppedOn || dragged.phase_id !== droppedOn.phase_id || dragged.parent_id !== droppedOn.parent_id) { showToast(root, "Reorder activities within the same phase and level."); return; }
      var siblings = plan.activities.filter(function (item) { return item.phase_id === dragged.phase_id && item.parent_id === dragged.parent_id; }).sort(byOrder);
      var from = siblings.indexOf(dragged); var to = siblings.indexOf(droppedOn);
      siblings.splice(to, 0, siblings.splice(from, 1)[0]);
      Promise.all(siblings.map(function (item, index) { return apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/tasks/" + encodeURIComponent(item.id), "PATCH", { order: index }); })).then(refreshPlanning).catch(function (error) { showToast(root, error.message); });
      draggedTaskId = "";
    });

    var drawingInput = workspace.querySelector("[data-drawing-input]");
    var image = workspace.querySelector("[data-drawing-image]");
    var canvas = workspace.querySelector("[data-drawing-canvas]");
    var surface = workspace.querySelector("[data-drawing-surface]");
    var drawingWrap = workspace.querySelector("[data-drawing-wrap]");
    var drawingSelect = workspace.querySelector("[data-drawing-select]");
    var deleteDrawingButton = workspace.querySelector('[data-action="delete-drawing"]');
    var ctx = canvas && canvas.getContext ? canvas.getContext("2d") : null;
    var annotations = [];
    var drawingDocumentId = "blank:" + siteId;
    var drawingDocuments = [];
    var preferredDrawingId = "";
    var drawingRefreshId = 0;
    var movingAnnotation = null;
    var panning = null;
    var hoveredAnnotationId = "";
    var cursorPoint = null;
    var pendingAngle = null;
    var rulerTop = workspace.querySelector("[data-ruler-top]");
    var rulerLeft = workspace.querySelector("[data-ruler-left]");
    var drawingGuides = workspace.querySelector("[data-drawing-guides]");
    var drawingMeasurement = workspace.querySelector("[data-drawing-measurement]");
    var drawingScaleInput = workspace.querySelector("[data-drawing-scale]");
    var drawingColorInput = workspace.querySelector("[data-drawing-color]");
    var drawingCalibrationToggle = workspace.querySelector("[data-drawing-calibrations]");
    var drawingCalibrationKey = "con-drawing-calibrations:" + siteId;
    var showDrawingCalibrations = localStorage.getItem(drawingCalibrationKey) === "true";
    if (drawingCalibrationToggle) {
      drawingCalibrationToggle.checked = showDrawingCalibrations;
      drawingCalibrationToggle.addEventListener("change", function () {
        showDrawingCalibrations = drawingCalibrationToggle.checked;
        localStorage.setItem(drawingCalibrationKey, String(showDrawingCalibrations));
        paintAnnotations();
        showDrawingTip(showDrawingCalibrations ? "Canvas measurements are visible." : "Canvas measurements are hidden. Hover over a mark to see its details.");
      });
    }
    var drawingColor = drawingColorInput ? drawingColorInput.value : "#d54836";
    if (drawingColorInput) drawingColorInput.addEventListener("change", function () { drawingColor = drawingColorInput.value; showDrawingTip("" + drawingColorInput.options[drawingColorInput.selectedIndex].text + " will be used for new marks. Existing marks keep their color."); });
    var drawingSnackbar = workspace.querySelector("[data-drawing-snackbar]");
    var drawingSnackbarMessage = workspace.querySelector("[data-drawing-snackbar-message]");
    var drawingSnackbarTimer = null;
    function showDrawingTip(message) {
      if (!drawingSnackbar || !message) return;
      if (drawingSnackbarTimer) window.clearTimeout(drawingSnackbarTimer);
      drawingSnackbarMessage.textContent = message; drawingSnackbar.hidden = false;
      drawingSnackbarTimer = window.setTimeout(function () { drawingSnackbar.hidden = true; }, 3800);
    }
    var annotationContextMenu = workspace.querySelector("[data-annotation-context-menu]");
    var annotationEditorOverlay = workspace.querySelector("[data-annotation-editor-overlay]");
    var editingAnnotation = null;
    function closeAnnotationContextMenu() { if (annotationContextMenu) annotationContextMenu.hidden = true; }
    function openAnnotationEditor(annotation) {
      if (!annotation || !annotationEditorOverlay) return;
      editingAnnotation = annotation; closeAnnotationContextMenu();
      var titleInput = workspace.querySelector("[data-edit-annotation-title]");
      var widthInput = workspace.querySelector("[data-edit-annotation-width]");
      var heightInput = workspace.querySelector("[data-edit-annotation-height]");
      var precisionInput = workspace.querySelector("[data-edit-annotation-precision]");
      var colorInput = workspace.querySelector("[data-edit-annotation-color]");
      var widthLabel = workspace.querySelector("[data-edit-width-label]");
      var heightWrap = workspace.querySelector("[data-edit-height-wrap]");
      var dimensions = workspace.querySelector("[data-edit-dimensions]");
      var angleFields = workspace.querySelector("[data-edit-angle-fields]");
      var diameterNote = workspace.querySelector("[data-edit-circle-diameter]");
      var tool = annotation.tool;
      var points = annotation.points || [];
      var xs = points.map(function (p) { return p.x * canvas.width; }); var ys = points.map(function (p) { return p.y * canvas.height; });
      var itemWidth = xs.length ? Math.max.apply(Math, xs) - Math.min.apply(Math, xs) : 0;
      var itemHeight = ys.length ? Math.max.apply(Math, ys) - Math.min.apply(Math, ys) : 0;
      if (tool === "circle" && points.length > 1) {
        if (annotation.circle_mode === "center-radius") {
          var rx = (points[1].x - points[0].x) * canvas.width; var ry = (points[1].y - points[0].y) * canvas.height;
          itemWidth = Math.hypot(rx, ry);
        } else {
          itemWidth = (Math.abs((points[1].x - points[0].x) * canvas.width) + Math.abs((points[1].y - points[0].y) * canvas.height)) / 4;
        }
        itemHeight = itemWidth;
      }
      if (tool === "line" || tool === "arrow") itemWidth = points.length > 1 ? Math.hypot((points[1].x - points[0].x) * canvas.width, (points[1].y - points[0].y) * canvas.height) : 0;
      if (tool === "angle" && points.length >= 3) itemWidth = Math.hypot((points[1].x - points[0].x) * canvas.width, (points[1].y - points[0].y) * canvas.height);
      if (tool === "pin") itemWidth = annotation.size_px || Math.max(8, canvas.width / 100) * 2;
      if (tool === "text") itemWidth = annotation.size_px || Math.max(14, canvas.width / 45);
      if (titleInput) titleInput.value = annotation.title || "Site note";
      if (widthInput) widthInput.value = Math.max(.001, canvasPixelsToMeters(itemWidth)).toFixed(2);
      if (heightInput) heightInput.value = Math.max(.001, canvasPixelsToMeters(itemHeight)).toFixed(2);
      if (precisionInput) precisionInput.value = String(Number.isInteger(Number(annotation.dimension_precision)) ? Math.max(0, Math.min(4, Number(annotation.dimension_precision))) : 2);
      if (colorInput) colorInput.value = annotation.color || "#d54836";
      if (heightWrap) heightWrap.hidden = ["circle", "pin", "text", "line", "arrow", "angle"].indexOf(tool) !== -1;
      if (dimensions) dimensions.hidden = tool === "angle";
      if (angleFields) angleFields.hidden = tool !== "angle";
      if (widthLabel) widthLabel.textContent = tool === "circle" ? "Radius (m)" : tool === "line" || tool === "arrow" ? "Length (m)" : tool === "pin" ? "Marker size (m)" : tool === "text" ? "Text size (m)" : "Width (m)";
      if (diameterNote) { diameterNote.hidden = tool !== "circle"; diameterNote.textContent = "Diameter: " + (canvasPixelsToMeters(itemWidth * 2)).toFixed(2) + " m"; }
      if (tool === "angle" && points.length >= 3) {
        var angle = workspace.querySelector("[data-edit-angle-degrees]");
        var primary = workspace.querySelector("[data-edit-angle-primary]");
        var secondary = workspace.querySelector("[data-edit-angle-secondary]");
        var showPrimary = workspace.querySelector("[data-edit-show-primary]");
        var showSecondary = workspace.querySelector("[data-edit-show-secondary]");
        var showArc = workspace.querySelector("[data-edit-show-arc]");
        if (angle) angle.value = String(annotation.angle_degrees || measuredAngle(points[0], points[1], points[2]));
        if (primary) primary.value = canvasPixelsToMeters(itemWidth).toFixed(2);
        if (secondary) secondary.value = canvasPixelsToMeters(Math.hypot((points[2].x - points[0].x) * canvas.width, (points[2].y - points[0].y) * canvas.height)).toFixed(2);
        if (showPrimary) showPrimary.checked = annotation.show_primary !== false;
        if (showSecondary) showSecondary.checked = annotation.show_secondary !== false;
        if (showArc) showArc.checked = annotation.show_arc !== false;
      }
      var content = document.getElementById("mainContent") || root; var rect = content.getBoundingClientRect();
      annotationEditorOverlay.style.left = Math.max(0, rect.left) + "px"; annotationEditorOverlay.style.top = Math.max(0, rect.top) + "px";
      annotationEditorOverlay.style.width = Math.max(0, Math.min(rect.width, window.innerWidth - Math.max(0, rect.left))) + "px";
      annotationEditorOverlay.style.height = Math.max(0, Math.min(rect.height, window.innerHeight - Math.max(0, rect.top))) + "px";
      annotationEditorOverlay.hidden = false;
      if (titleInput) titleInput.focus();
    }
    function closeAnnotationEditor() { if (annotationEditorOverlay) annotationEditorOverlay.hidden = true; editingAnnotation = null; }
    function saveAnnotationEditor(evt) {
      evt.preventDefault();
      var annotation = editingAnnotation; if (!annotation) return;
      var titleInput = workspace.querySelector("[data-edit-annotation-title]");
      var widthMeters = Number((workspace.querySelector("[data-edit-annotation-width]") || {}).value);
      var heightMeters = Number((workspace.querySelector("[data-edit-annotation-height]") || {}).value);
      var precisionInput = workspace.querySelector("[data-edit-annotation-precision]");
      var precision = precisionInput ? Math.max(0, Math.min(4, Number(precisionInput.value) || 0)) : 2;
      var colorInput = workspace.querySelector("[data-edit-annotation-color]");
      var tool = annotation.tool;
      var lengthOnly = tool === "line" || tool === "arrow";
      var angleMode = tool === "angle";
      var needsWidth = !angleMode;
      if ((needsWidth && (!Number.isFinite(widthMeters) || widthMeters <= 0)) || (!angleMode && !lengthOnly && tool !== "circle" && !["pin", "text"].includes(tool) && (!Number.isFinite(heightMeters) || heightMeters <= 0))) { showToast(root, "Enter valid dimensions greater than zero."); return; }
      var points = (annotation.points || []).map(function (p) { return { x: p.x, y: p.y }; });
      var patch = { title: titleInput.value.trim() || "Site note", color: colorInput ? colorInput.value : "#d54836", points: points, scale_cm_m: drawingScaleMeters, dimension_precision: precision };
      if (annotation.tool === "pin" || annotation.tool === "text") {
        patch.size_px = widthMeters * 37.7952756 / drawingScaleMeters;
      } else if (annotation.tool === "circle" && points.length > 1) {
        var centerX = annotation.circle_mode === "center-radius" ? points[0].x : (points[0].x + points[1].x) / 2;
        var centerY = annotation.circle_mode === "center-radius" ? points[0].y : (points[0].y + points[1].y) / 2;
        var dx = annotation.circle_mode === "center-radius" ? (points[1].x - points[0].x) * canvas.width : (points[1].x - points[0].x) * canvas.width / 2;
        var dy = annotation.circle_mode === "center-radius" ? (points[1].y - points[0].y) * canvas.height : (points[1].y - points[0].y) * canvas.height / 2;
        var oldRadius = Math.hypot(dx, dy) || 1;
        var radiusPx = widthMeters * 37.7952756 / drawingScaleMeters;
        points[0] = { x: centerX, y: centerY };
        points[1] = { x: centerX + dx / oldRadius * radiusPx / canvas.width, y: centerY + dy / oldRadius * radiusPx / canvas.height };
        patch.circle_mode = "center-radius";
        patch.measure = "r " + formatMeasure(radiusPx, precision) + " � � " + formatMeasure(radiusPx * 2, precision);
      } else if (angleMode && points.length >= 3) {
        var vertex = points[0];
        var degrees = Number((workspace.querySelector("[data-edit-angle-degrees]") || {}).value);
        var primaryMeters = Number((workspace.querySelector("[data-edit-angle-primary]") || {}).value);
        var secondaryMeters = Number((workspace.querySelector("[data-edit-angle-secondary]") || {}).value);
        if (!Number.isFinite(degrees) || degrees <= 0 || degrees > 180 || !Number.isFinite(primaryMeters) || primaryMeters <= 0 || !Number.isFinite(secondaryMeters) || secondaryMeters <= 0) { showToast(root, "Enter an angle between 0� and 180� and valid line lengths."); return; }
        var primaryDx = (points[1].x - vertex.x) * canvas.width; var primaryDy = (points[1].y - vertex.y) * canvas.height;
        var primaryAngle = Math.atan2(primaryDy, primaryDx); var secondaryDx = (points[2].x - vertex.x) * canvas.width; var secondaryDy = (points[2].y - vertex.y) * canvas.height;
        var turn = primaryDx * secondaryDy - primaryDy * secondaryDx < 0 ? -1 : 1;
        var primaryPx = primaryMeters * 37.7952756 / drawingScaleMeters; var secondaryPx = secondaryMeters * 37.7952756 / drawingScaleMeters;
        points[1] = { x: Math.max(0, Math.min(1, vertex.x + Math.cos(primaryAngle) * primaryPx / canvas.width)), y: Math.max(0, Math.min(1, vertex.y + Math.sin(primaryAngle) * primaryPx / canvas.height)) };
        var secondaryAngle = primaryAngle + turn * degrees * Math.PI / 180;
        points[2] = { x: Math.max(0, Math.min(1, vertex.x + Math.cos(secondaryAngle) * secondaryPx / canvas.width)), y: Math.max(0, Math.min(1, vertex.y + Math.sin(secondaryAngle) * secondaryPx / canvas.height)) };
        patch.angle_degrees = degrees;
        patch.show_primary = !!(workspace.querySelector("[data-edit-show-primary]") || {}).checked;
        patch.show_secondary = !!(workspace.querySelector("[data-edit-show-secondary]") || {}).checked;
        patch.show_arc = !!(workspace.querySelector("[data-edit-show-arc]") || {}).checked;
        patch.measure = measurementFor("angle", points, precision);
      } else if ((lengthOnly) && points.length >= 2) {
        var vx = (points[1].x - points[0].x) * canvas.width; var vy = (points[1].y - points[0].y) * canvas.height; var oldLength = Math.hypot(vx, vy) || 1;
        var nextLength = widthMeters * 37.7952756 / drawingScaleMeters;
        points[1] = { x: Math.max(0, Math.min(1, points[0].x + vx / oldLength * nextLength / canvas.width)), y: Math.max(0, Math.min(1, points[0].y + vy / oldLength * nextLength / canvas.height)) };
        patch.measure = measurementFor(tool, points, precision);
      } else if (points.length > 1) {
        var pxs = points.map(function (p) { return p.x * canvas.width; }); var pys = points.map(function (p) { return p.y * canvas.height; });
        var left = Math.min.apply(Math, pxs); var right = Math.max.apply(Math, pxs); var top = Math.min.apply(Math, pys); var bottom = Math.max.apply(Math, pys);
        var oldW = right - left; var oldH = bottom - top; var centerX = (left + right) / 2; var centerY = (top + bottom) / 2;
        var nextW = widthMeters * 37.7952756 / drawingScaleMeters; var nextH = heightMeters * 37.7952756 / drawingScaleMeters;
        points = points.map(function (p) { var px = p.x * canvas.width; var py = p.y * canvas.height; return { x: Math.max(0, Math.min(1, (oldW ? centerX + (px - centerX) * nextW / oldW : px) / canvas.width)), y: Math.max(0, Math.min(1, (oldH ? centerY + (py - centerY) * nextH / oldH : py) / canvas.height)) }; });
        if (annotation.tool === "angle" && points.length >= 3) { patch.angle_degrees = measuredAngle(points[0], points[1], points[2]); patch.measure = measurementFor("angle", points, precision); }
        else if (["line", "arrow", "rectangle", "highlight"].indexOf(annotation.tool) !== -1) patch.measure = measurementFor(annotation.tool, points, precision);
      }
      patch.points = points;
      apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/annotations/" + encodeURIComponent(annotation.id), "PATCH", patch).then(function () { closeAnnotationEditor(); return refreshDrawing(); }).catch(function (error) { showToast(root, error.message); });
    }
    var drawingScaleMeters = Number(localStorage.getItem("con-drawing-scale:" + siteId)) || 1;
    if (drawingScaleInput) { drawingScaleInput.value = drawingScaleMeters; drawingScaleInput.addEventListener("change", function () { drawingScaleMeters = Math.max(0.001, Number(drawingScaleInput.value) || 1); drawingScaleInput.value = drawingScaleMeters; localStorage.setItem("con-drawing-scale:" + siteId, String(drawingScaleMeters)); renderRulers(); updateDrawingGuides(); }); }
    var guideReadouts = { left: workspace.querySelector(".con-guide-readout-x-left"), right: workspace.querySelector(".con-guide-readout-x-right"), top: workspace.querySelector(".con-guide-readout-y-top"), bottom: workspace.querySelector(".con-guide-readout-y-bottom") };
    function canvasPixelsToMeters(length) { return length / 37.7952756 * drawingScaleMeters; }
    function formatMeasure(length, precision) { var meters = canvasPixelsToMeters(length); var digits = Number.isInteger(Number(precision)) ? Math.max(0, Math.min(4, Number(precision))) : meters >= 100 ? 0 : meters >= 10 ? 1 : 2; return meters.toFixed(digits) + " m"; }
    function drawAngleMark(context, vertex, first, second, label, color, options) {
      options = options || {};
      context.save(); context.strokeStyle = color; context.fillStyle = color; context.lineWidth = Math.max(3, canvas.width / 400);
      if (String(color).toLowerCase() === "#ffffff") { context.shadowColor = "rgba(15,23,42,.8)"; context.shadowBlur = 3; }
      context.beginPath(); if (options.showPrimary !== false) { context.moveTo(vertex.x, vertex.y); context.lineTo(first.x, first.y); } if (options.showSecondary !== false) { context.moveTo(vertex.x, vertex.y); context.lineTo(second.x, second.y); } context.stroke();
      var a1 = Math.atan2(first.y - vertex.y, first.x - vertex.x); var a2 = Math.atan2(second.y - vertex.y, second.x - vertex.x);
      var delta = ((a2 - a1) % (Math.PI * 2) + Math.PI * 2) % (Math.PI * 2); var direction = delta > Math.PI ? -1 : 1; var sweep = direction > 0 ? delta : Math.PI * 2 - delta;
      var radius = Math.max(18, Math.min(42, canvas.width / 35)); if (options.showArc !== false) { context.beginPath(); context.arc(vertex.x, vertex.y, radius, a1, a1 + direction * sweep, direction < 0); context.stroke(); }
      var degrees = Math.round(sweep * 180 / Math.PI);
      context.restore();
      return degrees;
    }
    function updateDrawingGuides() {
      if (!drawingGuides || !cursorPoint || !canvas) { if (drawingGuides) drawingGuides.hidden = true; return; }
      drawingGuides.hidden = false;
      var px = cursorPoint.x * (canvas.clientWidth || 1); var py = cursorPoint.y * (canvas.clientHeight || 1);
      drawingGuides.style.setProperty("--guide-x", px + "px"); drawingGuides.style.setProperty("--guide-y", py + "px");
      var x = formatMeasure(cursorPoint.x * canvas.width); var y = formatMeasure(cursorPoint.y * canvas.height);
      if (guideReadouts.left) guideReadouts.left.textContent = x; if (guideReadouts.right) guideReadouts.right.textContent = x;
      if (guideReadouts.top) guideReadouts.top.textContent = y; if (guideReadouts.bottom) guideReadouts.bottom.textContent = y;
    }
    function refreshDrawing() {
      if (!canvas || !ctx) return;
      var refreshId = ++drawingRefreshId;
      Promise.all([
        apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/annotations", "GET"),
        apiRequest("/sites/" + encodeURIComponent(siteId) + "/documents", "GET")
      ]).then(function (results) {
        // Ignore an older list request if a newer refresh has already run
        // (for example, the initial load finishing after an upload).
        if (refreshId !== drawingRefreshId) return;
        var allAnnotations = results[0] || [];
        drawingDocuments = (results[1] || []).filter(function (doc) { return (doc.content_type || "").indexOf("image/") === 0; });
        if (drawingSelect) {
          var selectedId = preferredDrawingId || drawingSelect.value || drawingDocumentId;
          preferredDrawingId = "";
          drawingSelect.replaceChildren();
          var blankOption = document.createElement("option"); blankOption.value = "blank:" + siteId; blankOption.textContent = "Blank canvas"; drawingSelect.appendChild(blankOption);
          drawingDocuments.forEach(function (doc) { var option = document.createElement("option"); option.value = doc.id; option.textContent = doc.original_name || doc.title || "Drawing"; drawingSelect.appendChild(option); });
          if (selectedId !== "blank:" + siteId && !drawingDocuments.some(function (doc) { return doc.id === selectedId; })) selectedId = drawingDocuments.length ? drawingDocuments[0].id : "blank:" + siteId;
          drawingSelect.value = selectedId;
        }
        var activeId = drawingSelect ? drawingSelect.value : drawingDocumentId;
        var documentRecord = drawingDocuments.find(function (doc) { return doc.id === activeId; });
        var wrap = drawingWrap;
        var empty = workspace.querySelector("[data-drawing-empty]");
        drawingDocumentId = documentRecord ? documentRecord.id : "blank:" + siteId;
        if (deleteDrawingButton) deleteDrawingButton.disabled = !documentRecord;
        annotations = allAnnotations.filter(function (item) { return item.document_id === drawingDocumentId; });
        if (empty) empty.hidden = !!documentRecord;
        if (wrap) wrap.hidden = false;
        if (documentRecord) {
          var url = API_BASE + "/sites/" + encodeURIComponent(siteId) + "/documents/" + encodeURIComponent(documentRecord.id) + "/download";
          image.hidden = false;
          if (surface) { surface.style.height = "auto"; surface.style.aspectRatio = "auto"; }
          // A failed first request leaves dataset.source set. Check the
          // actual loaded image as well so selecting it again retries.
          var needsImageLoad = image.dataset.source !== url || image.naturalWidth === 0 || image.currentSrc !== new URL(url, window.location.href).href;
          if (needsImageLoad) {
            image.dataset.source = url;
            image.onload = function () {
              if (drawingDocumentId !== documentRecord.id) return;
              image.hidden = false;
              if (empty) empty.hidden = true;
              sizeCanvas(); paintAnnotations(); centerDrawing();
            };
            image.onerror = function () {
              if (drawingDocumentId !== documentRecord.id) return;
              image.hidden = true;
              if (empty) { empty.textContent = "Could not display this drawing. Select it again to retry, or upload a PNG, JPG or JPEG image."; empty.hidden = false; }
            };
            image.src = url;
          }
          else { sizeCanvas(); paintAnnotations(); }
        } else {
          image.hidden = true; image.removeAttribute("src"); image.dataset.source = "";
          if (surface) { surface.style.width = (drawingZoom * 100) + "%"; surface.style.height = "auto"; surface.style.aspectRatio = "3 / 2"; }
          canvas.width = 1200; canvas.height = 800; paintAnnotations(); renderRulers();
        }
        renderAnnotationList();
      }).catch(function (error) { if (refreshId === drawingRefreshId) showToast(root, error.message || "Could not load drawings."); });
    }
    function sizeCanvas() {
      if (!image || !canvas || !image.naturalWidth) return;
      if (surface) { surface.style.width = (drawingZoom * 100) + "%"; surface.style.aspectRatio = "auto"; }
      canvas.width = image.naturalWidth; canvas.height = image.naturalHeight;
      paintAnnotations(); renderRulers();
    }
    function centerDrawing() {
      if (!surface || !drawingWrap) return;
      window.requestAnimationFrame(function () {
        drawingWrap.scrollLeft = Math.max(0, (surface.offsetWidth - drawingWrap.clientWidth) / 2);
        drawingWrap.scrollTop = Math.max(0, (surface.offsetHeight - drawingWrap.clientHeight) / 2);
      });
    }
    function paintAnnotations() {
      if (!ctx || !canvas) return;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      annotations.forEach(function (item) {
        if (item.visible === false) return;
        var points = item.points || [];
        if (!points.length) return;
        var isHovered = item.id === hoveredAnnotationId;
        ctx.save();
        var itemColor = item.color || "#d54836";
        ctx.strokeStyle = isHovered ? "#f59e0b" : itemColor; ctx.fillStyle = isHovered ? "#f59e0b" : itemColor; ctx.lineWidth = Math.max(3, canvas.width / 400) + (isHovered ? 4 : 0);
        if (isHovered) { ctx.shadowColor = "rgba(245, 158, 11, .85)"; ctx.shadowBlur = 12; }
        else if (String(itemColor).toLowerCase() === "#ffffff") { ctx.shadowColor = "rgba(15,23,42,.75)"; ctx.shadowBlur = 3; }
        if (item.tool === "pin") {
          var pinRadius = item.size_px ? item.size_px / 2 : Math.max(8, canvas.width / 100);
          ctx.beginPath(); ctx.arc(points[0].x * canvas.width, points[0].y * canvas.height, pinRadius, 0, Math.PI * 2); ctx.fill();
        } else if (item.tool === "text") {
          ctx.font = (item.size_px ? Math.max(8, item.size_px) : Math.max(14, canvas.width / 45)) + "px sans-serif";
          ctx.fillText(item.title, points[0].x * canvas.width, points[0].y * canvas.height);
        } else if (item.tool === "rectangle" || item.tool === "highlight") {
          if (item.tool === "highlight") { ctx.globalAlpha = 0.18; ctx.fillRect(points[0].x * canvas.width, points[0].y * canvas.height, (points[1].x - points[0].x) * canvas.width, (points[1].y - points[0].y) * canvas.height); ctx.globalAlpha = 1; }
          ctx.strokeRect(points[0].x * canvas.width, points[0].y * canvas.height, (points[1].x - points[0].x) * canvas.width, (points[1].y - points[0].y) * canvas.height);
        } else if (item.tool === "circle") {
          var circleCenterX = item.circle_mode === "center-radius" ? points[0].x * canvas.width : (points[0].x + points[1].x) * canvas.width / 2;
          var circleCenterY = item.circle_mode === "center-radius" ? points[0].y * canvas.height : (points[0].y + points[1].y) * canvas.height / 2;
          var circleRadiusX = item.circle_mode === "center-radius" ? (points[1].x - points[0].x) * canvas.width : (points[1].x - points[0].x) * canvas.width / 2;
          var circleRadiusY = item.circle_mode === "center-radius" ? (points[1].y - points[0].y) * canvas.height : (points[1].y - points[0].y) * canvas.height / 2;
          var radius = item.circle_mode === "center-radius" ? Math.hypot(circleRadiusX, circleRadiusY) : null;
          ctx.beginPath(); if (item.circle_mode === "center-radius") ctx.arc(circleCenterX, circleCenterY, radius, 0, Math.PI * 2); else ctx.ellipse(circleCenterX, circleCenterY, Math.abs(circleRadiusX), Math.abs(circleRadiusY), 0, 0, Math.PI * 2); ctx.stroke();
        } else if (item.tool === "angle" && points.length >= 3) {
          var vertex = { x: points[0].x * canvas.width, y: points[0].y * canvas.height };
          var first = { x: points[1].x * canvas.width, y: points[1].y * canvas.height };
          var second = { x: points[2].x * canvas.width, y: points[2].y * canvas.height };
          drawAngleMark(ctx, vertex, first, second, (item.angle_degrees || 0) + "�", isHovered ? "#f59e0b" : itemColor, { showPrimary: item.show_primary !== false, showSecondary: item.show_secondary !== false, showArc: item.show_arc !== false });
          if (showDrawingCalibrations && item.show_primary !== false) drawCalibrationLabel(ctx, formatMeasure(Math.hypot((points[1].x - points[0].x) * canvas.width, (points[1].y - points[0].y) * canvas.height), item.dimension_precision === undefined ? 2 : item.dimension_precision), { x: (vertex.x + first.x) / 2, y: (vertex.y + first.y) / 2 }, Math.atan2(first.y - vertex.y, first.x - vertex.x));
          if (showDrawingCalibrations && item.show_secondary !== false) drawCalibrationLabel(ctx, formatMeasure(Math.hypot((points[2].x - points[0].x) * canvas.width, (points[2].y - points[0].y) * canvas.height), item.dimension_precision === undefined ? 2 : item.dimension_precision), { x: (vertex.x + second.x) / 2, y: (vertex.y + second.y) / 2 }, Math.atan2(second.y - vertex.y, second.x - vertex.x));
        } else {
          ctx.beginPath(); ctx.moveTo(points[0].x * canvas.width, points[0].y * canvas.height);
          points.slice(1).forEach(function (point) { ctx.lineTo(point.x * canvas.width, point.y * canvas.height); }); ctx.stroke();
          if (item.tool === "arrow" && points.length > 1) {
            var end = points[points.length - 1]; var prior = points[points.length - 2];
            var x = end.x * canvas.width; var y = end.y * canvas.height;
            var angle = Math.atan2((end.y - prior.y) * canvas.height, (end.x - prior.x) * canvas.width);
            var head = Math.max(10, canvas.width / 80);
            ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - head * Math.cos(angle - Math.PI / 6), y - head * Math.sin(angle - Math.PI / 6)); ctx.lineTo(x - head * Math.cos(angle + Math.PI / 6), y - head * Math.sin(angle + Math.PI / 6)); ctx.closePath(); ctx.fill();
          }
        }
        if (showDrawingCalibrations && item.measure && item.tool === "angle") {
          var angleLabelPoint = shapeCenter(item.tool, points, item.circle_mode);
          drawCalibrationLabel(ctx, (item.angle_degrees || 0) + "�", angleLabelPoint, 0);
        } else if (showDrawingCalibrations && item.measure && item.tool !== "text" && item.tool !== "pin") {
          var labelPoint = shapeCenter(item.tool, points, item.circle_mode); var centerLabel = item.measure;
          ctx.font = Math.max(13, canvas.width / 60) + "px sans-serif"; var labelWidth = ctx.measureText(centerLabel).width + 12;
        ctx.fillStyle = "rgba(255,255,255,.72)"; ctx.fillRect(labelPoint.x - labelWidth / 2, labelPoint.y - 11, labelWidth, 22);
          ctx.fillStyle = isHovered ? "#a45a00" : "#9f1239"; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(centerLabel, labelPoint.x, labelPoint.y); ctx.textAlign = "start"; ctx.textBaseline = "alphabetic";
        }
        ctx.restore();
      });
      if (showDrawingCalibrations && stroke && drawingTool === "angle" && stroke.length >= 3) {
        drawAngleMark(ctx, { x: stroke[0].x * canvas.width, y: stroke[0].y * canvas.height }, { x: stroke[1].x * canvas.width, y: stroke[1].y * canvas.height }, { x: stroke[2].x * canvas.width, y: stroke[2].y * canvas.height }, "", drawingColor);
        var previewVertex = { x: stroke[0].x * canvas.width, y: stroke[0].y * canvas.height }; var previewFirst = { x: stroke[1].x * canvas.width, y: stroke[1].y * canvas.height };
        drawCalibrationLabel(ctx, formatMeasure(Math.hypot(previewFirst.x - previewVertex.x, previewFirst.y - previewVertex.y), 2), { x: (previewVertex.x + previewFirst.x) / 2, y: (previewVertex.y + previewFirst.y) / 2 }, Math.atan2(previewFirst.y - previewVertex.y, previewFirst.x - previewVertex.x));
      }
    }
    function renderRulers() {
      if (!canvas) return;
      var canvasRect = canvas.getBoundingClientRect();
      function drawRuler(el, total, cssTotal, horizontal) {
        if (!el) return; el.replaceChildren();
        var rulerRect = el.getBoundingClientRect();
        var cssPerCanvasPixel = cssTotal / Math.max(1, total); var metersPerCanvasPixel = drawingScaleMeters / 37.7952756; var pixelsPerMeter = cssPerCanvasPixel / metersPerCanvasPixel;
        var roughStep = 70 / Math.max(.0001, pixelsPerMeter); var magnitude = Math.pow(10, Math.floor(Math.log10(Math.max(.0001, roughStep)))); var normalized = roughStep / magnitude;
        var step = (normalized < 2 ? 1 : normalized < 5 ? 2 : 5) * magnitude;
        // Position zero against the actual canvas edge. This keeps the ruler
        // in step with the centered surface at every zoom and scroll offset.
        el.style.width = "100%"; el.style.height = "100%";
        var origin = horizontal ? canvasRect.left - rulerRect.left : canvasRect.top - rulerRect.top;
        var available = horizontal ? el.clientWidth : el.clientHeight;
        var maxMeters = total * metersPerCanvasPixel;
        var firstTick = Math.max(0, Math.ceil((-origin / pixelsPerMeter) / step - 1e-8));
        var lastTick = Math.min(Math.floor(maxMeters / step + 1e-8), Math.floor(((available - origin) / pixelsPerMeter) / step + 1e-8));
        for (var tickIndex = firstTick; tickIndex <= lastTick; tickIndex += 1) {
          var value = tickIndex * step; var tick = document.createElement("span"); tick.className = "con-ruler-tick";
          tick.style[horizontal ? "left" : "top"] = (origin + value * pixelsPerMeter) + "px"; tick.textContent = value + "m"; el.appendChild(tick);
        }
        el.dataset.axis = horizontal ? "x" : "y";
      }
      drawRuler(rulerTop, canvas.width, canvas.clientWidth || canvas.width, true); drawRuler(rulerLeft, canvas.height, canvas.clientHeight || canvas.height, false);
      if (cursorPoint) {
        if (rulerTop) rulerTop.style.setProperty("--cursor-position", (canvasRect.left - rulerTop.getBoundingClientRect().left + cursorPoint.x * (canvas.clientWidth || 1)) + "px");
        if (rulerLeft) rulerLeft.style.setProperty("--cursor-position", (canvasRect.top - rulerLeft.getBoundingClientRect().top + cursorPoint.y * (canvas.clientHeight || 1)) + "px");
      }
    }
    window.addEventListener("resize", renderRulers);
    if (window.ResizeObserver && drawingWrap) {
      var rulerResizeObserver = new ResizeObserver(renderRulers);
      rulerResizeObserver.observe(drawingWrap);
      if (surface) rulerResizeObserver.observe(surface);
      if (canvas) rulerResizeObserver.observe(canvas);
    }
    function renderAnnotationList() {
      var list = workspace.querySelector("[data-annotation-list]"); if (!list) return;
      list.replaceChildren();
      annotations.forEach(function (item) {
        var row = document.createElement("div"); row.className = "con-annotation-row";
        var linkedActivity = plan.activities.find(function (activity) { return activity.id === item.activity_id; });
        var text = document.createElement("span"); text.textContent = item.title + (linkedActivity ? " · " + linkedActivity.title : "");
        var visible = document.createElement("input"); visible.type = "checkbox"; visible.checked = item.visible !== false; visible.dataset.annotationVisible = item.id; visible.setAttribute("aria-label", "Show " + item.title);
        var edit = createButton("Edit note", "edit-annotation", item.id);
        var remove = createButton("Remove", "delete-annotation", item.id);
        row.append(text, visible, edit, remove); list.appendChild(row);
      });
    }
    function pointFromEvent(evt) {
      var rect = canvas.getBoundingClientRect();
      return { x: Math.max(0, Math.min(1, (evt.clientX - rect.left) / rect.width)), y: Math.max(0, Math.min(1, (evt.clientY - rect.top) / rect.height)) };
    }
    function distanceToSegment(point, start, end) {
      var dx = end.x - start.x; var dy = end.y - start.y;
      var lengthSquared = dx * dx + dy * dy;
      var amount = lengthSquared ? Math.max(0, Math.min(1, ((point.x - start.x) * dx + (point.y - start.y) * dy) / lengthSquared)) : 0;
      return Math.hypot(point.x - (start.x + amount * dx), point.y - (start.y + amount * dy));
    }
    function findAnnotationAt(normalizedPoint) {
      var point = { x: normalizedPoint.x * canvas.width, y: normalizedPoint.y * canvas.height };
      var closest = null; var closestDistance = 14 * canvas.width / Math.max(1, canvas.clientWidth);
      annotations.forEach(function (item) {
        if (item.visible === false || !item.points || !item.points.length) return;
        var points = item.points.map(function (part) { return { x: part.x * canvas.width, y: part.y * canvas.height }; });
        var distance = Infinity;
        if (item.tool === "rectangle" || item.tool === "highlight") {
          var left = Math.min(points[0].x, points[1].x); var right = Math.max(points[0].x, points[1].x);
          var top = Math.min(points[0].y, points[1].y); var bottom = Math.max(points[0].y, points[1].y);
          if (point.x >= left && point.x <= right && point.y >= top && point.y <= bottom) distance = 0;
          else distance = Math.min(distanceToSegment(point, { x: left, y: top }, { x: right, y: top }), distanceToSegment(point, { x: right, y: top }, { x: right, y: bottom }), distanceToSegment(point, { x: right, y: bottom }, { x: left, y: bottom }), distanceToSegment(point, { x: left, y: bottom }, { x: left, y: top }));
        } else if (item.tool === "circle" && points.length > 1) {
          if (item.circle_mode === "center-radius") {
            var circleRadius = Math.hypot(points[1].x - points[0].x, points[1].y - points[0].y);
            distance = Math.abs(Math.hypot(point.x - points[0].x, point.y - points[0].y) - circleRadius);
          } else {
            var cx = (points[0].x + points[1].x) / 2; var cy = (points[0].y + points[1].y) / 2;
            var rx = Math.abs(points[1].x - points[0].x) / 2; var ry = Math.abs(points[1].y - points[0].y) / 2;
            if (rx && ry) { var ellipsePosition = Math.pow((point.x - cx) / rx, 2) + Math.pow((point.y - cy) / ry, 2); distance = ellipsePosition <= 1 ? 0 : Math.abs(Math.sqrt(ellipsePosition) - 1) * Math.min(rx, ry); }
            else distance = Math.hypot(point.x - points[0].x, point.y - points[0].y);
          }
        } else if (item.tool === "pin" || item.tool === "text") {
          distance = Math.hypot(point.x - points[0].x, point.y - points[0].y);
          if (item.tool === "pin") distance = Math.max(0, distance - (item.size_px ? item.size_px / 2 : Math.max(8, canvas.width / 100)));
        } else {
          for (var index = 1; index < points.length; index += 1) distance = Math.min(distance, distanceToSegment(point, points[index - 1], points[index]));
        }
        if (distance < closestDistance) { closest = item; closestDistance = distance; }
      });
      return closest;
    }
    function showAnnotationTooltip(item, evt) {
      var tooltip = workspace.querySelector("[data-annotation-tooltip]");
      if (!tooltip || !surface || !item) return;
      tooltip.replaceChildren();
      var label = document.createElement("strong"); label.textContent = "Drawing note";
      var note = document.createElement("span"); note.textContent = item.title || "Site note";
      tooltip.append(label, note);
      var details = item.measure || (item.tool === "angle" && item.angle_degrees ? item.angle_degrees + "° angle" : "");
      if (details) { var measurement = document.createElement("span"); measurement.className = "con-drawing-tooltip-measure"; measurement.textContent = details; tooltip.appendChild(measurement); }
      tooltip.hidden = false;
      var rect = surface.getBoundingClientRect();
      tooltip.style.left = Math.max(8, Math.min(rect.width - tooltip.offsetWidth - 8, evt.clientX - rect.left + 12)) + "px";
      tooltip.style.top = Math.max(8, Math.min(rect.height - tooltip.offsetHeight - 8, evt.clientY - rect.top + 12)) + "px";
    }
    if (drawingInput) drawingInput.addEventListener("change", function () {
      if (!drawingInput.files.length) return;
      var body = new FormData(); Array.from(drawingInput.files).forEach(function (file) { body.append("documents", file); });
      fetch(API_BASE + "/sites/" + encodeURIComponent(siteId) + "/documents", { method: "POST", body: body })
        .then(function (response) { return response.json().then(function (result) { if (!response.ok || !result.success) throw new Error(result.error && result.error.message || "Upload failed."); return result; }); })
        .then(function (result) { var saved = Array.isArray(result.data) ? result.data : (result.data.saved || []); if (saved.length) preferredDrawingId = saved[0].id; return refreshDrawing(); }).catch(function (error) { showToast(root, error.message); }).then(function () { drawingInput.value = ""; });
    });
    if (drawingSelect) drawingSelect.addEventListener("change", refreshDrawing);
    onClick(workspace, '[data-action="delete-drawing"]', function () {
      if (!drawingSelect || drawingSelect.value === "blank:" + siteId) return;
      var selected = drawingDocuments.find(function (doc) { return doc.id === drawingSelect.value; });
      if (!selected || !window.confirm("Delete “" + (selected.original_name || selected.title || "this drawing") + "” and its annotations?")) return;
      apiRequest("/sites/" + encodeURIComponent(siteId) + "/documents/" + encodeURIComponent(selected.id), "DELETE").then(function () { drawingSelect.value = "blank:" + siteId; return refreshDrawing(); }).catch(function (error) { showToast(root, error.message); });
    });
    function setDrawingTool(tool) {
      drawingTool = tool; pendingAngle = null;
      workspace.querySelectorAll('[data-action="drawing-tool"]').forEach(function (button) { button.classList.toggle("is-active", button.dataset.tool === tool); });
      if (canvas) canvas.style.cursor = tool === "select" ? "default" : tool === "pan" ? "grab" : "crosshair";
      if (tool !== "select") { hoveredAnnotationId = ""; var tooltip = workspace.querySelector("[data-annotation-tooltip]"); if (tooltip) tooltip.hidden = true; paintAnnotations(); }
    }
    onClick(workspace, '[data-action="drawing-tool"]', function (button) { setDrawingTool(button.dataset.tool); showDrawingTip(drawingTool === "pin" ? "Click the drawing to add a marker." : drawingTool === "angle" ? "Drag from the angle vertex. The second ray previews at your selected angle." : drawingTool === "circle" ? "Click and hold at the circle center, then drag to set its radius." : "Draw on the plan, then release to save."); });
    onClick(workspace, '[data-action="dismiss-drawing-tip"]', function () { if (drawingSnackbarTimer) window.clearTimeout(drawingSnackbarTimer); if (drawingSnackbar) drawingSnackbar.hidden = true; });
    onClick(workspace, '[data-action="drawing-zoom"]', function (button) {
      drawingZoom = button.dataset.zoom === "reset" ? 1 : Math.max(0.5, Math.min(3, drawingZoom + (button.dataset.zoom === "in" ? 0.25 : -0.25)));
      if (surface) surface.style.width = (drawingZoom * 100) + "%";
      var zoomLabel = workspace.querySelector("[data-zoom-label]");
      if (zoomLabel) zoomLabel.textContent = Math.round(drawingZoom * 100) + "%";
      if (image && image.complete) sizeCanvas();
      renderRulers();
      centerDrawing();
    });
    onClick(workspace, '[data-context-edit]', function () {
      var annotationId = annotationContextMenu ? annotationContextMenu.dataset.annotationId : "";
      var annotation = annotations.find(function (item) { return item.id === annotationId; });
      openAnnotationEditor(annotation);
    });
    onClick(workspace, '[data-context-delete]', function () {
      var annotationId = annotationContextMenu && annotationContextMenu.dataset.annotationId;
      if (!annotationId) return;
      closeAnnotationContextMenu();
      apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/annotations/" + encodeURIComponent(annotationId), "DELETE").then(refreshDrawing).catch(function (error) { showToast(root, error.message); });
    });
    onClick(workspace, '[data-action="cancel-annotation-edit"]', closeAnnotationEditor);
    if (annotationEditorOverlay) annotationEditorOverlay.addEventListener("click", function (evt) { if (evt.target === annotationEditorOverlay) closeAnnotationEditor(); });
    var annotationEditorForm = workspace.querySelector("[data-annotation-editor]");
    if (annotationEditorForm) annotationEditorForm.addEventListener("submit", saveAnnotationEditor);
    var editRadiusInput = workspace.querySelector("[data-edit-annotation-width]");
    var editDiameterOutput = workspace.querySelector("[data-edit-circle-diameter]");
    if (editRadiusInput && editDiameterOutput) editRadiusInput.addEventListener("input", function () {
      if (!editingAnnotation || editingAnnotation.tool !== "circle") return;
      var radius = Number(editRadiusInput.value);
      editDiameterOutput.textContent = "Diameter: " + (Number.isFinite(radius) && radius > 0 ? (radius * 2).toFixed(2) + " m" : "�");
    });
    onClick(workspace, '[data-plan-action="edit-annotation"]', function (button) {
      var annotation = annotations.find(function (item) { return item.id === button.dataset.planId; });
      openAnnotationEditor(annotation);
    });
    onClick(workspace, '[data-action="clear-annotations"]', function () {
      if (!annotations.length || !window.confirm("Remove all drawing annotations?")) return;
      Promise.all(annotations.map(function (item) { return apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/annotations/" + encodeURIComponent(item.id), "DELETE"); })).then(refreshDrawing).catch(function (error) { showToast(root, error.message); });
    });
    onClick(workspace, '[data-plan-action="delete-annotation"]', function (button) { apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/annotations/" + encodeURIComponent(button.dataset.planId), "DELETE").then(refreshDrawing).catch(function (error) { showToast(root, error.message); }); });
    if (canvas) {
      canvas.addEventListener("contextmenu", function (evt) {
        var point = pointFromEvent(evt); var annotation = findAnnotationAt(point);
        if (!annotation || !annotationContextMenu) { closeAnnotationContextMenu(); return; }
        evt.preventDefault(); hoveredAnnotationId = annotation.id; paintAnnotations();
        annotationContextMenu.dataset.annotationId = annotation.id;
        annotationContextMenu.style.left = Math.max(8, Math.min(window.innerWidth - 150, evt.clientX)) + "px";
        annotationContextMenu.style.top = Math.max(8, Math.min(window.innerHeight - 90, evt.clientY)) + "px";
        annotationContextMenu.hidden = false;
        var editChoice = annotationContextMenu.querySelector("[data-context-edit]"); if (editChoice) editChoice.focus();
      });
      canvas.addEventListener("pointerdown", function (evt) {
        if (!drawingDocumentId) return;
        var point = pointFromEvent(evt);
        if (drawingTool === "pan") {
          panning = { x: evt.clientX, y: evt.clientY, left: drawingWrap.scrollLeft, top: drawingWrap.scrollTop };
          canvas.setPointerCapture(evt.pointerId);
          return;
        }
        if (drawingTool === "select") {
          var nearest = findAnnotationAt(point);
          if (!nearest) return;
          hoveredAnnotationId = nearest.id;
          paintAnnotations();
          canvas.style.cursor = "grabbing";
          movingAnnotation = { item: nearest, start: point, original: nearest.points.map(function (part) { return { x: part.x, y: part.y }; }) };
          canvas.setPointerCapture(evt.pointerId);
          return;
        }
        stroke = drawingTool === "angle" ? [point, point, point] : [point];
        canvas.setPointerCapture(evt.pointerId);
        if (drawingTool === "pin" || drawingTool === "text") finishStroke();
      });
      canvas.addEventListener("pointermove", function (evt) {
        cursorPoint = pointFromEvent(evt); updateDrawingGuides();
        var canvasRect = canvas.getBoundingClientRect();
        if (rulerTop) rulerTop.style.setProperty("--cursor-position", (canvasRect.left - rulerTop.getBoundingClientRect().left + cursorPoint.x * (canvas.clientWidth || 1)) + "px");
        if (rulerLeft) rulerLeft.style.setProperty("--cursor-position", (canvasRect.top - rulerLeft.getBoundingClientRect().top + cursorPoint.y * (canvas.clientHeight || 1)) + "px");
        if (panning) {
          drawingWrap.scrollLeft = panning.left - (evt.clientX - panning.x);
          drawingWrap.scrollTop = panning.top - (evt.clientY - panning.y);
          return;
        }
        if (movingAnnotation) {
          var currentPoint = pointFromEvent(evt);
          var dx = currentPoint.x - movingAnnotation.start.x; var dy = currentPoint.y - movingAnnotation.start.y;
          movingAnnotation.item.points = movingAnnotation.original.map(function (part) { return { x: Math.max(0, Math.min(1, part.x + dx)), y: Math.max(0, Math.min(1, part.y + dy)) }; });
          paintAnnotations();
          return;
        }
        if (drawingTool === "select" && !stroke) {
          var hovered = findAnnotationAt(pointFromEvent(evt));
          var nextHoveredId = hovered ? hovered.id : "";
          if (nextHoveredId !== hoveredAnnotationId) { hoveredAnnotationId = nextHoveredId; paintAnnotations(); }
          canvas.style.cursor = hovered ? "grab" : "default";
          var tooltip = workspace.querySelector("[data-annotation-tooltip]");
          if (hovered) showAnnotationTooltip(hovered, evt);
          else if (tooltip) tooltip.hidden = true;
          paintAnnotations();
          return;
        }
        if (!stroke) return;
        if (drawingTool === "freehand") stroke.push(pointFromEvent(evt));
        else if (drawingTool === "angle") { var angleEnd = pointFromEvent(evt); stroke = [stroke[0], angleEnd, angleEndpointFromPrimary(stroke[0], angleEnd)]; }
        else if (drawingTool !== "pin" && drawingTool !== "text") stroke = [stroke[0], pointFromEvent(evt)];
        paintAnnotations();
        if (drawingMeasurement && drawingTool !== "freehand" && drawingTool !== "pin" && drawingTool !== "text") positionDrawingMeasurement(drawingTool, stroke);
        if (drawingTool !== "pin" && drawingTool !== "text" && drawingTool !== "angle") {
      ctx.strokeStyle = drawingColor; ctx.lineWidth = Math.max(3, canvas.width / 400);
      if (drawingColor === "#ffffff") { ctx.shadowColor = "rgba(15,23,42,.8)"; ctx.shadowBlur = 3; }
      ctx.beginPath();
          if ((drawingTool === "rectangle" || drawingTool === "highlight") && stroke.length > 1) {
            ctx.strokeRect(stroke[0].x * canvas.width, stroke[0].y * canvas.height, (stroke[1].x - stroke[0].x) * canvas.width, (stroke[1].y - stroke[0].y) * canvas.height);
          } else if (drawingTool === "circle" && stroke.length > 1) {
            var previewX = stroke[0].x * canvas.width; var previewY = stroke[0].y * canvas.height;
            var previewRadius = Math.hypot((stroke[1].x - stroke[0].x) * canvas.width, (stroke[1].y - stroke[0].y) * canvas.height);
            ctx.arc(previewX, previewY, previewRadius, 0, Math.PI * 2); ctx.stroke();
          } else {
            ctx.moveTo(stroke[0].x * canvas.width, stroke[0].y * canvas.height);
            stroke.slice(1).forEach(function (point) { ctx.lineTo(point.x * canvas.width, point.y * canvas.height); }); ctx.stroke();
          }
        }
      });
      function endDrawingPointer() {
        if (panning) { panning = null; return; }
        if (movingAnnotation) {
          var moved = movingAnnotation.item; movingAnnotation = null;
          canvas.style.cursor = "grab";
          var patch = { points: moved.points };
          if (moved.tool === "angle") { patch.angle_degrees = measuredAngle(moved.points[0], moved.points[1], moved.points[2]); patch.dimension_precision = moved.dimension_precision === undefined ? 2 : moved.dimension_precision; patch.measure = measurementFor("angle", moved.points, patch.dimension_precision); patch.scale_cm_m = drawingScaleMeters; patch.title = "Angle " + patch.angle_degrees + " deg � " + formatMeasure(Math.hypot((moved.points[1].x - moved.points[0].x) * canvas.width, (moved.points[1].y - moved.points[0].y) * canvas.height), patch.dimension_precision); }
          else if (["line", "arrow", "rectangle", "circle", "highlight"].indexOf(moved.tool) !== -1) { patch.measure = measurementFor(moved.tool, moved.points, moved.dimension_precision === undefined ? 2 : moved.dimension_precision); patch.scale_cm_m = drawingScaleMeters; }
          apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/annotations/" + encodeURIComponent(moved.id), "PATCH", patch).then(refreshDrawing).catch(function (error) { showToast(root, error.message); });
          return;
        }
        if (stroke && drawingTool === "angle") { var shape = stroke; var degrees = measuredAngle(shape[0], shape[1], shape[2]); saveAngle(shape[0], shape[1], shape[2], degrees); stroke = null; paintAnnotations(); }
        else if (stroke && drawingTool !== "pin" && drawingTool !== "text") finishStroke();
        if (drawingMeasurement) drawingMeasurement.hidden = true;
      }
      canvas.addEventListener("pointerup", endDrawingPointer);
      canvas.addEventListener("pointercancel", endDrawingPointer);
      canvas.addEventListener("pointerleave", function () {
        if (movingAnnotation) return;
        hoveredAnnotationId = "";
        canvas.style.cursor = drawingTool === "select" ? "default" : "crosshair";
        var tooltip = workspace.querySelector("[data-annotation-tooltip]");
        if (tooltip) tooltip.hidden = true;
        cursorPoint = null;
        if (rulerTop) rulerTop.style.setProperty("--cursor-position", "-100px");
        if (rulerLeft) rulerLeft.style.setProperty("--cursor-position", "-100px");
        updateDrawingGuides();
        paintAnnotations();
      });
      drawingWrap.addEventListener("scroll", renderRulers);
    }
    workspace.addEventListener("pointerdown", function (evt) { if (annotationContextMenu && !annotationContextMenu.hidden && !annotationContextMenu.contains(evt.target)) closeAnnotationContextMenu(); });
    function angleEndpointFromPrimary(vertex, first, targetOverride) {
      var target = Number(targetOverride) || Number((workspace.querySelector("[data-angle-target]") || {}).value) || 90;
      var dx = (first.x - vertex.x) * canvas.width; var dy = (first.y - vertex.y) * canvas.height;
      var base = Math.atan2(dy, dx) + target * Math.PI / 180; var length = Math.hypot(dx, dy);
      return { x: Math.max(0, Math.min(1, vertex.x + Math.cos(base) * length / canvas.width)), y: Math.max(0, Math.min(1, vertex.y + Math.sin(base) * length / canvas.height)) };
    }
    function measurementFor(tool, points, precision) {
      if (!points || points.length < 2) return "";
      var width = Math.abs(points[1].x - points[0].x) * canvas.width; var height = Math.abs(points[1].y - points[0].y) * canvas.height;
      if (tool === "angle" && points.length >= 3) { var secondaryLength = Math.hypot((points[2].x - points[0].x) * canvas.width, (points[2].y - points[0].y) * canvas.height); return formatMeasure(Math.hypot(width, height), precision) + " primary � " + measuredAngle(points[0], points[1], points[2]) + "� � " + formatMeasure(secondaryLength, precision) + " secondary"; }
      if (tool === "circle") { var radius = Math.hypot(width, height); return "r " + formatMeasure(radius, precision) + " � � " + formatMeasure(radius * 2, precision); }
      if (tool === "rectangle" || tool === "highlight") return formatMeasure(width, precision) + " � " + formatMeasure(height, precision);
      return formatMeasure(Math.hypot(width, height), precision);
    }
    function drawCalibrationLabel(context, text, point, angle) {
      context.save(); context.translate(point.x, point.y);
      if (angle > Math.PI / 2 || angle < -Math.PI / 2) angle += Math.PI;
      context.rotate(angle); context.font = Math.max(13, canvas.width / 60) + "px sans-serif"; context.textAlign = "center"; context.textBaseline = "middle";
      var width = context.measureText(text).width + 12; context.fillStyle = "rgba(255,255,255,.64)"; context.fillRect(-width / 2, -11, width, 22);
      context.fillStyle = "#9f1239"; context.fillText(text, 0, 0); context.restore();
    }
    function shapeCenter(tool, points, circleMode) {
      if (tool === "circle" && circleMode === "center-radius") return { x: points[0].x * canvas.width, y: points[0].y * canvas.height };
      if (tool === "angle" && points.length >= 3) {
        var v = points[0]; var a = { x: (points[1].x - v.x) * canvas.width, y: (points[1].y - v.y) * canvas.height }; var b = { x: (points[2].x - v.x) * canvas.width, y: (points[2].y - v.y) * canvas.height };
        var al = Math.hypot(a.x, a.y) || 1; var bl = Math.hypot(b.x, b.y) || 1; var bx = a.x / al + b.x / bl; var by = a.y / al + b.y / bl; var bisectorLength = Math.hypot(bx, by) || 1;
        var inset = Math.min(al, bl) * .42;
        return { x: v.x * canvas.width + bx / bisectorLength * inset, y: v.y * canvas.height + by / bisectorLength * inset };
      }
      return { x: (points[0].x + points[1].x) / 2 * canvas.width, y: (points[0].y + points[1].y) / 2 * canvas.height };
    }
    function positionDrawingMeasurement(tool, points) {
      if (!drawingMeasurement || !points || points.length < 2) return;
      var center = shapeCenter(tool, points, tool === "circle" ? "center-radius" : "");
      drawingMeasurement.style.left = (center.x / canvas.width * (canvas.clientWidth || canvas.width)) + "px";
      drawingMeasurement.style.top = (center.y / canvas.height * (canvas.clientHeight || canvas.height)) + "px";
      drawingMeasurement.style.transform = "translate(-50%, -50%)";
      drawingMeasurement.textContent = tool === "angle" && points.length >= 3 ? measuredAngle(points[0], points[1], points[2]) + "�" : measurementFor(tool, points, 2); drawingMeasurement.hidden = false;
    }
    function measuredAngle(vertex, first, second) {
      var ax = (first.x - vertex.x) * canvas.width; var ay = (first.y - vertex.y) * canvas.height; var bx = (second.x - vertex.x) * canvas.width; var by = (second.y - vertex.y) * canvas.height;
      var cosine = (ax * bx + ay * by) / (Math.hypot(ax, ay) * Math.hypot(bx, by) || 1);
      return Math.round(Math.acos(Math.max(-1, Math.min(1, cosine))) * 180 / Math.PI);
    }
    function saveAngle(vertex, first, second, angle) {
      var title = "Angle " + angle + "� � " + formatMeasure(Math.hypot((first.x - vertex.x) * canvas.width, (first.y - vertex.y) * canvas.height), 2); var activitySelect = workspace.querySelector("[data-annotation-activity]");
      apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/annotations", "POST", { title: title, status: "open", tool: "angle", color: drawingColor, angle_degrees: angle, dimension_precision: 2, measure: measurementFor("angle", [vertex, first, second], 2), scale_cm_m: drawingScaleMeters, points: [vertex, first, second], document_id: drawingDocumentId, activity_id: activitySelect ? activitySelect.value : "" }).then(function (record) { setDrawingTool("select"); hoveredAnnotationId = record.id; return refreshDrawing(); }).catch(function (error) { showToast(root, error.message); });
    }
    function drawingExportDataUrl() {
      if (!canvas) return "";
      var snapshot = document.createElement("canvas"); snapshot.width = canvas.width; snapshot.height = canvas.height;
      var snapshotContext = snapshot.getContext("2d");
      if (image && !image.hidden && image.complete) snapshotContext.drawImage(image, 0, 0, snapshot.width, snapshot.height);
      var savedCursor = cursorPoint; var savedHover = hoveredAnnotationId; cursorPoint = null; hoveredAnnotationId = ""; paintAnnotations(); snapshotContext.drawImage(canvas, 0, 0); cursorPoint = savedCursor; hoveredAnnotationId = savedHover; paintAnnotations();
      return snapshot.toDataURL("image/png");
    }
    function exportDrawingFile() {
      var dataUrl = drawingExportDataUrl(); if (!dataUrl) return null;
      var binary = atob(dataUrl.split(",")[1]); var bytes = new Uint8Array(binary.length);
      for (var i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
      return new File([bytes], "construction-drawing.png", { type: "image/png" });
    }
    function downloadDrawing(file) { if (!file) return; var link = document.createElement("a"); link.href = URL.createObjectURL(file); link.download = file.name; link.click(); window.setTimeout(function () { URL.revokeObjectURL(link.href); }, 1000); }
    onClick(workspace, '[data-action="print-drawing"]', function () {
      var data = drawingExportDataUrl(); if (!data) return;
      var printWindow = window.open("", "_blank");
      if (!printWindow) { showToast(root, "Allow popups to print this drawing."); return; }
      printWindow.document.write('<!doctype html><html><head><title>Construction drawing</title><style>body{margin:0;padding:16px}img{display:block;max-width:100%;height:auto;margin:auto}@media print{body{padding:0}}</style></head><body><img src="' + data + '" alt="Construction drawing"></body></html>'); printWindow.document.close(); printWindow.onload = function () { printWindow.focus(); printWindow.print(); };
    });
    var shareOverlay = workspace.querySelector("[data-share-overlay]");
    var shareMainContent = null;
    var sharePreviousOverflow = "";
    var sharePreviousOverscroll = "";
    function closeShareDialog() {
      if (shareOverlay) shareOverlay.hidden = true;
      if (shareMainContent) { shareMainContent.style.overflow = sharePreviousOverflow; shareMainContent.style.overscrollBehavior = sharePreviousOverscroll; shareMainContent = null; }
    }
    function positionShareDialog() {
      if (!shareOverlay) return;
      var content = document.getElementById("mainContent") || root; var rect = content.getBoundingClientRect();
      shareOverlay.style.left = Math.max(0, rect.left) + "px"; shareOverlay.style.top = Math.max(0, rect.top) + "px";
      shareOverlay.style.width = Math.max(0, Math.min(rect.width, window.innerWidth - Math.max(0, rect.left))) + "px";
      shareOverlay.style.height = Math.max(0, Math.min(rect.height, window.innerHeight - Math.max(0, rect.top))) + "px";
    }
    onClick(workspace, '[data-action="share-drawing"]', function () {
      if (!shareOverlay) return;
      var preview = workspace.querySelector("[data-share-preview]"); if (preview) preview.src = drawingExportDataUrl();
      var detailList = workspace.querySelector("[data-share-site-details]");
      if (detailList) {
        detailList.replaceChildren();
        var fields = [["Site", root.dataset.siteName || "Construction site"], ["Location", (root.querySelector('[data-profile-field="location"]') || {}).textContent || "Not provided"], ["Client", (root.querySelector('[data-profile-field="client"]') || {}).textContent || "Not provided"], ["Project type", root.dataset.projectType || "Not specified"], ["Drawing", drawingDocuments.find(function (doc) { return doc.id === drawingDocumentId; })?.original_name || "Blank canvas"]];
        fields.forEach(function (field) { var term = document.createElement("dt"); term.textContent = field[0]; var value = document.createElement("dd"); value.textContent = field[1]; detailList.append(term, value); });
      }
      var caption = workspace.querySelector("[data-share-caption]");
      if (caption) caption.value = ["Site: " + (root.dataset.siteName || "Construction site"), "Location: " + ((root.querySelector('[data-profile-field="location"]') || {}).textContent || "Not provided"), "Client: " + ((root.querySelector('[data-profile-field="client"]') || {}).textContent || "Not provided"), "Project type: " + (root.dataset.projectType || "Not specified"), "Drawing annotations:", annotations.length ? annotations.map(function (item) { var linked = plan.activities.find(function (activity) { return activity.id === item.activity_id; }); return "� " + item.tool + ": " + item.title + (item.measure ? " � " + item.measure : item.tool === "angle" ? " � " + item.angle_degrees + " deg" : "") + (linked ? " (Activity: " + linked.title + ")" : ""); }).join("\n") : "� None"].join("\n");
      var mainContent = document.getElementById("mainContent");
      if (mainContent && shareMainContent !== mainContent) { shareMainContent = mainContent; sharePreviousOverflow = mainContent.style.overflow; sharePreviousOverscroll = mainContent.style.overscrollBehavior; mainContent.style.overflow = "hidden"; mainContent.style.overscrollBehavior = "none"; }
      shareOverlay.hidden = false; positionShareDialog();
    });
    onClick(workspace, '[data-action="close-share-dialog"]', closeShareDialog);
    onClick(workspace, '[data-share-overlay]', function (overlay, evt) { if (evt.target === shareOverlay) closeShareDialog(); });
    onClick(workspace, '[data-share-provider]', function (button) {
      var channel = button.dataset.shareProvider; var caption = workspace.querySelector("[data-share-caption]"); var file = exportDrawingFile();
      // Integrations can listen for this event, call preventDefault(), and
      // send the editable caption plus image and structured site/mark data.
      var event = new CustomEvent("construction:drawing-share", { bubbles: true, cancelable: true, detail: { provider: channel, siteId: siteId, siteName: root.dataset.siteName || "Construction site", siteDetails: { name: root.dataset.siteName || "Construction site", location: (root.querySelector('[data-profile-field="location"]') || {}).textContent || "", client: (root.querySelector('[data-profile-field="client"]') || {}).textContent || "", projectType: root.dataset.projectType || "" }, caption: caption ? caption.value : "", image: file, imageDataUrl: drawingExportDataUrl(), annotations: annotations.slice(), documentId: drawingDocumentId } });
      workspace.dispatchEvent(event);
      if (event.defaultPrevented) { closeShareDialog(); return; }
      if (channel === "native" && navigator.share && file && (!navigator.canShare || navigator.canShare({ files: [file] }))) navigator.share({ title: root.dataset.siteName || "Construction drawing", text: caption ? caption.value : "", files: [file] }).catch(function (error) { if (error.name !== "AbortError") showToast(root, "Could not open the device share sheet."); });
      else showToast(root, "The " + channel + " sharing integration is ready for your API connection.");
    });
    window.addEventListener("resize", function () { if (shareOverlay && !shareOverlay.hidden) positionShareDialog(); });
    window.addEventListener("scroll", function () { if (shareOverlay && !shareOverlay.hidden) positionShareDialog(); }, true);
    workspace.addEventListener("keydown", function (evt) {
      if (evt.key === "Escape" && shareOverlay && !shareOverlay.hidden) closeShareDialog();
      if (evt.key === "Escape" && annotationEditorOverlay && !annotationEditorOverlay.hidden) closeAnnotationEditor();
      if (evt.key === "Escape" && annotationContextMenu && !annotationContextMenu.hidden) closeAnnotationContextMenu();
    });
    function finishStroke() {
      var points = stroke; stroke = null;
      if (!points || !points.length) return;
      if (["line", "arrow", "rectangle", "circle", "highlight"].indexOf(drawingTool) !== -1 && points.length < 2) points = [points[0], points[0]];
      var note = drawingTool === "text" ? window.prompt("Text to place on the drawing:", "Site note") : "";
      if (drawingTool === "text" && note === null) return;
      var measure = ["line", "arrow", "rectangle", "circle", "highlight"].indexOf(drawingTool) !== -1 ? measurementFor(drawingTool, points, 2) : "";
      var title = note ? note.trim() : (measure ? drawingTool.charAt(0).toUpperCase() + drawingTool.slice(1) + " � " + measure : drawingTool === "pin" ? "Site marker" : "Site note");
      var activitySelect = workspace.querySelector("[data-annotation-activity]");
      apiRequest("/sites/" + encodeURIComponent(siteId) + "/records/annotations", "POST", { title: title, status: "open", tool: drawingTool, color: drawingColor, dimension_precision: 2, circle_mode: drawingTool === "circle" ? "center-radius" : undefined, points: points, measure: measure, scale_cm_m: drawingScaleMeters, document_id: drawingDocumentId, activity_id: activitySelect ? activitySelect.value : "" })
        .then(refreshDrawing).catch(function (error) { showToast(root, error.message); });
    }

    loadPlan();
  }

  // -----------------------------------------------------------------------
  // Add Site form
  // -----------------------------------------------------------------------
  function bindLocationCapture(form, root) {
    onClick(form, '[data-action="capture-site-location"]', function (button) {
      var locationPicker = window.loadLocation || window.loadlocation;
      if (typeof locationPicker === "function") return locationPicker(button);
      if (!navigator.geolocation) return showToast(root, "Location detection is not available in this browser.");
      button.disabled = true;
      navigator.geolocation.getCurrentPosition(function (position) {
        var lat = position.coords.latitude;
        var lon = position.coords.longitude;
        var addressField = button.dataset.addressField && document.getElementById(button.dataset.addressField);
        var latitudeField = button.dataset.latitudeField && document.getElementById(button.dataset.latitudeField);
        var longitudeField = button.dataset.longitudeField && document.getElementById(button.dataset.longitudeField);
        var resultField = button.dataset.locationResultField && document.getElementById(button.dataset.locationResultField);
        var statusField = button.dataset.locationStatusField && document.getElementById(button.dataset.locationStatusField);
        var captured = "Coordinates: " + lat.toFixed(5) + ", " + lon.toFixed(5);
        if (addressField) addressField.value = "Location " + lat.toFixed(5) + ", " + lon.toFixed(5);
        if (latitudeField) latitudeField.value = lat;
        if (longitudeField) longitudeField.value = lon;
        if (resultField) resultField.textContent = captured;
        if (statusField) statusField.textContent = "Current location captured";
        button.disabled = false;
      }, function () {
        button.disabled = false;
        showToast(root, "Could not detect your location. Check browser location permissions and try again.");
      }, { enableHighAccuracy: true, timeout: 12000 });
    });
  }

  function bindAddSiteForm(root) {
    var form = root.querySelector('[data-form="add-site"]');
    if (!form) return;
    bindLocationCapture(form, root);

    form.addEventListener("reset", function () {
      var status = root.querySelector("#con-site-location-status");
      if (status) window.setTimeout(function () { status.textContent = "Location not captured"; }, 0);
      var result = root.querySelector("#con-site-location-result-text");
      if (result) window.setTimeout(function () { result.textContent = "Capture a location to see the address here."; }, 0);
    });

    form.addEventListener("submit", function (evt) {
      evt.preventDefault();
      var submitBtn = form.querySelector("[data-submit-add-site]");
      var payload = {
        name: form.elements["name"].value.trim(),
        client: form.elements["client"].value.trim(),
        location: form.elements["location"].value.trim(),
        latitude: form.elements["latitude"].value,
        longitude: form.elements["longitude"].value,
        project_type: "residential",
        status: "planning"
      };
      var setup = {
        project_type: payload.project_type,
        building_type: "Apartment",
        floors: 1,
        basement: "no",
        roof_type: "Pitched roof",
        structural_system: "Reinforced concrete",
        floor_area: null
      };

      if (!payload.name || !payload.location || payload.latitude === "" || payload.longitude === "") {
        showToast(root, "Project name and a captured site location are required.");
        return;
      }
      payload.latitude = Number(payload.latitude);
      payload.longitude = Number(payload.longitude);

      setBusy(submitBtn, true, "Creating…");

      apiPost("/sites", payload)
        .then(function (res) {
          if (!res || !res.success) {
            throw new Error((res && res.error && res.error.message) || "Could not create site.");
          }
          return apiPost("/sites/" + encodeURIComponent(res.data.id) + "/planning", setup).then(function (plan) {
            if (!plan || !plan.success) throw new Error(plan && plan.error && plan.error.message || "The project was saved, but its baseline could not be generated.");
            return res;
          });
        })
        .then(function (res) {
          var cardAdded = addSiteCardToGrid(root, res.data);
          closeAllModals(root);
          form.reset();
          if (!cardAdded) {
            showToast(root, "The site was saved, but its list could not be displayed. Reload Construction to refresh the site list.");
            return;
          }
          showToast(root, res.data.name + " was added. Open the site to configure its building setup.");
        })
        .catch(function (err) {
          showToast(root, err.message || "Something went wrong creating the site.");
        })
        .then(function () {
          setBusy(submitBtn, false, "Create Site");
        });
    });
  }

  function addSiteCardToGrid(root, site) {
    var grid = root.querySelector("[data-sites-grid]");
    if (!grid) return false;
    var empty = grid.querySelector("[data-empty-state]");
    if (empty) empty.remove();
    var filterEmpty = grid.querySelector("[data-filter-empty]");
    if (filterEmpty) filterEmpty.remove();
    var article = buildSiteCard(site);
    grid.insertBefore(article, grid.firstChild);
    var count = root.querySelector("[data-site-count]");
    if (count) {
      var total = grid.querySelectorAll(".con-site-card").length;
      count.textContent = total + (total === 1 ? " project" : " projects");
    }
    return true;
  }

  function buildSiteCard(site) {
    var archived = !!site.archived || site.status === "archived";
    var article = document.createElement("article");
    article.className = "con-site-card";
    article.setAttribute("role", "link"); article.tabIndex = 0;
    article.setAttribute("aria-label", "Open " + (site.name || "construction site"));
    article.dataset.siteId = site.id; article.dataset.status = archived ? "archived" : site.status;
    article.dataset.client = site.client || ""; article.dataset.location = site.location || ""; article.dataset.projectCode = site.project_code || "";
    article.innerHTML = '<div class="con-site-menu-wrap"><button type="button" class="con-site-menu-btn" data-action="toggle-site-menu" aria-haspopup="true" aria-expanded="false" aria-label="Site actions"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="12" cy="19" r="1"/></svg></button><div class="con-site-menu con-hidden" role="menu"><button type="button" data-action="archive-site">Archive site</button><button type="button" data-action="restore-site" hidden>Restore site</button><button type="button" class="con-site-menu-danger" data-action="permanently-delete-site" hidden>Delete permanently</button><button type="button" data-action="upload-to-site">Upload document</button><button type="button" data-action="view-alerts">View alerts</button></div></div><div class="con-site-card-top"><div><h3 class="con-site-name"></h3><div class="con-site-location"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/></svg><span data-loc></span></div></div><span class="con-status"></span></div><div class="con-site-progress"><div class="con-progress-row"><span>Progress</span><span class="con-progress-value"></span></div><div class="con-progress-track" role="progressbar" aria-valuenow="0" aria-valuemin="0" aria-valuemax="100"><div class="con-progress-fill"></div></div></div><div class="con-site-stats"><div><div class="con-site-stat-label">Workers</div><div class="con-site-stat-value" data-workers></div></div><div><div class="con-site-stat-label">Budget</div><div class="con-site-stat-value" data-budget></div></div></div><div class="con-site-phase">Phase: <strong data-phase></strong></div><div class="con-site-eta">Expected completion: <span data-eta></span></div>';
    var menuWrap = article.querySelector(".con-site-menu-wrap");
    var cardTop = article.querySelector(".con-site-card-top");
    var statusBadge = article.querySelector(".con-status");
    var progressSection = article.querySelector(".con-site-progress");
    var statsSection = article.querySelector(".con-site-stats");
    var phaseLabel = article.querySelector(".con-site-phase");
    var etaLabel = article.querySelector(".con-site-eta");
    var body = document.createElement("div");
    body.className = "con-site-body";
    if (cardTop && menuWrap) cardTop.insertBefore(menuWrap, cardTop.firstChild);
    if (cardTop && statusBadge) cardTop.appendChild(statusBadge);
    article.appendChild(body);
    [cardTop, progressSection, statsSection, phaseLabel, etaLabel].forEach(function (element) {
      if (element) body.appendChild(element);
    });

    article.querySelector(".con-site-name").textContent = site.name || "Untitled site";
    article.querySelector("[data-loc]").textContent = site.location || "Location not set";
    var status = article.querySelector(".con-status"); status.textContent = archived ? "Archived" : (site.status_label || site.status || "Planning"); status.className = "con-status con-status-" + (archived ? "archived" : site.status);
    var progress = Number(site.progress || 0); article.querySelector(".con-site-progress").querySelector(".con-progress-value").textContent = progress + "%";
    article.querySelector("[role=progressbar]").setAttribute("aria-valuenow", progress); article.querySelector(".con-progress-fill").style.width = progress + "%";
    article.querySelector("[data-workers]").textContent = site.workers || 0; article.querySelector("[data-budget]").textContent = site.budget_display || "�";
    article.querySelector("[data-phase]").textContent = site.current_phase || "Not set"; article.querySelector("[data-eta]").textContent = site.expected_completion || "Not set";
    if (archived) {
      article.querySelector('[data-action="archive-site"]').hidden = true;
      article.querySelector('[data-action="restore-site"]').hidden = false;
      article.querySelector('[data-action="permanently-delete-site"]').hidden = false;
      article.querySelector('[data-action="upload-to-site"]').hidden = true;
      article.querySelector('[data-action="view-alerts"]').hidden = true;
    }
    return article;
  }

  // -----------------------------------------------------------------------
  // File uploads — Add Site form (queued, sent after site creation) and
  // the standalone per-site upload modal (sent immediately).
  // -----------------------------------------------------------------------
  function bindUploadZones(root) {
    var zones = root.querySelectorAll("[data-upload-zone]");
    for (var i = 0; i < zones.length; i++) {
      (function (zone) {
        var input = zone.querySelector("[data-upload-input]");
        if (!input) return;

        zone.addEventListener("click", function () { input.click(); });
        zone.addEventListener("keydown", function (evt) {
          if (evt.key === "Enter" || evt.key === " ") {
            evt.preventDefault();
            input.click();
          }
        });
        input.addEventListener("click", function (evt) { evt.stopPropagation(); });

        input.addEventListener("change", function () {
          queueFiles(zone, input.files);
          input.value = "";
        });

        ["dragenter", "dragover"].forEach(function (evtName) {
          zone.addEventListener(evtName, function (evt) {
            evt.preventDefault();
            zone.classList.add("con-upload-drag");
          });
        });
        ["dragleave", "drop"].forEach(function (evtName) {
          zone.addEventListener(evtName, function (evt) {
            evt.preventDefault();
            zone.classList.remove("con-upload-drag");
          });
        });
        zone.addEventListener("drop", function (evt) {
          if (evt.dataTransfer && evt.dataTransfer.files) {
            queueFiles(zone, evt.dataTransfer.files);
          }
        });
      })(zones[i]);
    }
  }

  function queueFiles(zone, fileList) {
    var form = closest(zone, "form");
    var listEl = form ? form.querySelector("[data-upload-list]") : null;
    if (!listEl) return;

    form.__conQueuedFiles = form.__conQueuedFiles || [];

    for (var i = 0; i < fileList.length; i++) {
      var file = fileList[i];
      form.__conQueuedFiles.push(file);

      var li = document.createElement("li");
      li.dataset.fileName = file.name;
      li.innerHTML =
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>' +
        '<span class="con-file-name"></span>' +
        '<span class="con-file-status">queued</span>' +
        '<button type="button" class="con-file-remove" aria-label="Remove file">' +
          '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6L6 18"/><path d="M6 6l12 12"/></svg>' +
        '</button>';
      li.querySelector(".con-file-name").textContent = file.name;
      li.querySelector(".con-file-remove").addEventListener("click", function () {
        var name = li.dataset.fileName;
        form.__conQueuedFiles = (form.__conQueuedFiles || []).filter(function (f) { return f !== file; });
        li.remove();
        if (!listEl.children.length) listEl.classList.add("con-hidden");
      });

      listEl.appendChild(li);
    }
    listEl.classList.remove("con-hidden");
  }

  function clearUploadList(form) {
    form.__conQueuedFiles = [];
    var listEl = form.querySelector("[data-upload-list]");
    if (listEl) {
      listEl.innerHTML = "";
      listEl.classList.add("con-hidden");
    }
  }

  // Uploaded once we have a real site id (Add Site flow creates the site
  // first via JSON, then attaches any queued files with multipart/form-data).
  function uploadQueuedFiles(root, form, siteId) {
    var files = form.__conQueuedFiles || [];
    if (!files.length) return Promise.resolve();

    var fd = new FormData();
    for (var i = 0; i < files.length; i++) fd.append("documents", files[i]);

    return fetch(API_BASE + "/sites/" + encodeURIComponent(siteId) + "/documents", {
      method: "POST",
      body: fd
    })
      .then(function (r) { return r.json().catch(function () { return {}; }); })
      .catch(function () {
        showToast(root, "Site created, but some files failed to upload.");
      });
  }

  function bindStandaloneUploadForm(root) {
    var form = root.querySelector('[data-form="upload-standalone"]');
    if (!form) return;

    form.addEventListener("submit", function (evt) {
      evt.preventDefault();
      var modal = root.querySelector('[data-modal="upload"]');
      var siteId = modal ? modal.dataset.targetSiteId : "";
      var files = form.__conQueuedFiles || [];
      var submitBtn = form.querySelector("[data-submit-upload]");

      if (!siteId) {
        showToast(root, "No site selected for this upload.");
        return;
      }
      if (!files.length) {
        showToast(root, "Choose at least one file first.");
        return;
      }

      setBusy(submitBtn, true, "Uploading…");

      var fd = new FormData();
      for (var i = 0; i < files.length; i++) fd.append("documents", files[i]);

      fetch(API_BASE + "/sites/" + encodeURIComponent(siteId) + "/documents", {
        method: "POST",
        body: fd
      })
        .then(function (r) { return r.json(); })
        .then(function (res) {
          if (!res || !res.success) {
            throw new Error((res && res.error && res.error.message) || "Upload failed.");
          }
          closeAllModals(root);
          clearUploadList(form);
          showToast(root, files.length + (files.length === 1 ? " file" : " files") + " uploaded.");
        })
        .catch(function (err) {
          showToast(root, err.message || "Upload failed.");
        })
        .then(function () {
          setBusy(submitBtn, false, "Upload");
        });
    });
  }

  // -----------------------------------------------------------------------
  // Toasts
  // -----------------------------------------------------------------------
  var toastTimer = null;
  function showToast(root, message) {
    var toast = root.querySelector("[data-toast]");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("con-toast-visible");
    if (toastTimer) window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      toast.classList.remove("con-toast-visible");
    }, 3200);
  }

  // -----------------------------------------------------------------------
  // Small helpers
  // -----------------------------------------------------------------------
  function setBusy(btn, busy, label) {
    if (!btn) return;
    btn.disabled = busy;
    if (label) btn.textContent = label;
  }

  function onClick(root, selector, handler) {
    root.addEventListener("click", function (evt) {
      var el = evt.target.closest ? evt.target.closest(selector) : null;
      if (el && root.contains(el)) handler(el, evt);
    });
  }

  function closest(el, selector) {
    return el.closest ? el.closest(selector) : null;
  }

  function handleDocumentClick(evt) {
    if (!currentRoot || !document.body.contains(currentRoot)) return;
    if (!currentRoot.contains(evt.target)) return;
    // Close open site-card menus when clicking anywhere that isn't the
    // toggle button itself (that button's own handler already stopped
    // propagation, so this only fires for genuine outside clicks).
    closeAllSiteMenus(currentRoot);
  }

  function handleDocumentKeydown(evt) {
    if (evt.key === "Escape" && currentRoot) {
      closeAllModals(currentRoot);
      closeAllSiteMenus(currentRoot);
    }
  }

  // -----------------------------------------------------------------------
  // Minimal fetch wrappers
  // -----------------------------------------------------------------------
  function apiGet(path) {
    return fetch(API_BASE + path, { headers: { Accept: "application/json" } })
      .then(function (r) { return r.json(); });
  }
  bindTileNav
  //initializeConstructionSite

  function apiPost(path, body) {
    return fetch(API_BASE + path, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(body)
    }).then(function (r) {
      return r.json().then(function (result) {
        if (result && result.code === "operating_unit_limit_reached") {
          if (typeof window.handleOperatingUnitLimit === "function") {
            window.handleOperatingUnitLimit(result);
          }
          result.success = false;
          result.error = {
            message: "No site was created. Upgrade the workspace plan, then try again."
          };
        }
        return result;
      });
    });
  }

  // Exposed globally so the host app can call it after injecting markup,
  // per the module contract. No other globals are created.
  window.initializeConstruction = initializeConstruction;

  //###########################################################################
  /* ================================================================
   UOMS CONSTRUCTION — PROCUREMENT
   construction.js
   ================================================================
   
   PURPOSE
   -------
   Fully interactive Construction Procurement workflow.

   FLOW
   ----
   Need
      ↓
   Request
      ↓
   Review
      ↓
   Approval
      ↓
   Supplier / quotation
      ↓
   Purchase order
      ↓
   Supplier commitment
      ↓
   Delivery
      ↓
   Inspection
      ↓
   Reconciliation
      ↓
   Acceptance / rejection
      ↓
   Outstanding quantity
      ↓
   Completion / payment handoff

   IMPORTANT
   ---------
   Procurement data is intended to come from Flask.

   The API routes are centralized in PROCUREMENT_API below.
   If your existing Flask route names differ, change them THERE,
   not throughout this file.

================================================================ */

/*!
 * UOMS Construction · Procurement workflow
 * Single self-contained file. Plug-and-play with the supplied #constructionProcurement markup.
 *
 * Flow: need → request → approval → sourcing → quotation → comparison → PO → commitment
 *       → delivery → inspection → accept/reject → outstanding → completion
 */
(function () {
    'use strict';

    /* ======================================================================
     * 0. Double-include guard (a second evaluation just re-runs init()).
     * ==================================================================== */
    var GUARD = Symbol.for('uoms.construction.procurement');
    if (window[GUARD]) { window[GUARD].init(); return; }

    /* ======================================================================
     * 1. Configuration & integration points
     * ==================================================================== */
    var CONFIG = {
        rootId: 'constructionProcurement',
        tabId: 'con-tab-procurement',
        flashMs: 7000
    };

    var SUPPLIER_ROUTE = '/suppliers/:id';

    // Flip to true once a messaging endpoint exists (see API.messages + sendSupplierMessage).
    var MESSAGING_ENABLED = false;

    var BASE_PERMISSIONS = {
        canCreateRequest: true,
        canApproveRequest: true,
        canRequestQuotation: true,
        canCreatePurchaseOrder: true,
        canReceiveDelivery: true,
        canInspectDelivery: true,
        canRejectDelivery: true,
        canViewSupplierPrices: true,
        canContactSupplier: true
    };

    /* ----- Centralised API layer (no endpoint strings anywhere else) ----- */
    var API = (function () {
        var base = function (s) { return '/construction/api/sites/' + encodeURIComponent(s) + '/procurement'; };
        return {
            overview: base,
            materials: function (s) { return base(s) + '/materials'; },
            suppliers: function (s) { return base(s) + '/suppliers'; },
            requests: function (s) { return base(s) + '/requests'; },
            request: function (s, id) { return base(s) + '/requests/' + id; },
            approve: function (s, id) { return base(s) + '/requests/' + id + '/approve'; },
            reject: function (s, id) { return base(s) + '/requests/' + id + '/reject'; },
            quotations: function (s) { return base(s) + '/quotations'; },
            quotation: function (s, id) { return base(s) + '/quotations/' + id; },
            orders: function (s) { return base(s) + '/orders'; },
            order: function (s, id) { return base(s) + '/orders/' + id; },
            deliveries: function (s) { return base(s) + '/deliveries'; },
            delivery: function (s, id) { return base(s) + '/deliveries/' + id; },
            accept: function (s, id) { return base(s) + '/deliveries/' + id + '/accept'; },
            messages: function (s) { return base(s) + '/messages'; } // FUTURE: not implemented in Flask yet
        };
    })();

    /* ======================================================================
     * 2. Utilities
     * ==================================================================== */
    var esc = function (v) {
        return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    };
    var lc = function (v) { return String(v == null ? '' : v).toLowerCase(); };
    var num = function (v) { var n = parseFloat(v); return isFinite(n) ? n : 0; };
    var sameId = function (a, b) { return a != null && b != null && String(a) === String(b); };
    var byId = function (list, id) { return (list || []).find(function (x) { return sameId(x.id, id); }); };
    var uniq = function (arr) { return arr.filter(function (v, i) { return arr.indexOf(v) === i; }); };
    var delay = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
    var ic = function (name) { return '<i class="fa-solid ' + name + '" aria-hidden="true"></i>'; };

    var fmtQty = function (n) { return (Math.round(num(n) * 100) / 100).toLocaleString('en-KE'); };
    var PLURAL_UNITS = ['bag', 'sheet', 'roll', 'length', 'piece', 'trip', 'tonne', 'litre', 'set', 'pair', 'bar', 'box', 'tin', 'bucket', 'unit', 'pc'];
    var qtyText = function (q, unit) {
        var n = num(q), u = unit || '';
        if (u && n !== 1 && PLURAL_UNITS.indexOf(lc(u)) > -1) u += 's';
        return fmtQty(n) + (u ? ' ' + u : '');
    };
    var money = function (n) {
        return (n == null || n === '') ? '—' : 'KES ' + Math.round(num(n)).toLocaleString('en-KE');
    };
    var dateOf = function (v) { var d = v ? new Date(v) : null; return d && !isNaN(d) ? d : null; };
    var fmtDate = function (v) {
        var d = dateOf(v);
        return d ? d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) : '—';
    };
    var fmtDateTime = function (v) {
        var d = dateOf(v);
        return d ? d.toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '';
    };
    var isOverdue = function (v) {
        var d = dateOf(v); if (!d) return false;
        var t = new Date(); t.setHours(0, 0, 0, 0); return d < t;
    };
    var todayISO = function () { return new Date().toISOString().slice(0, 10); };

    /* ======================================================================
     * 3. State
     * ==================================================================== */
    var ctrl = null, root = null, panel = null, drawer = null, backdrop = null, modal = null;
    var lastFocus = null, flashTimer = null, state = null;
    var procurementModalState = null;

    function freshState() {
        return {
            siteId: null, view: 'overview', loaded: false, loading: false, error: null,
            overview: {}, materials: [], suppliers: [], requests: [], quotations: [], orders: [], deliveries: [],
            filters: { requests: 'active', orders: 'active' },
            flash: null, highlightId: null,
            draft: null, modal: null,
            busy: {}, permissions: Object.assign({}, BASE_PERMISSIONS)
        };
    }
    var can = function (p) { return !!state.permissions[p]; };
    var priceText = function (n) { return can('canViewSupplierPrices') ? money(n) : 'Restricted'; };

    function updateProcurementModalBounds() {
        var main = document.getElementById('mainContent');
        if (!main || !backdrop || backdrop.hidden) return;
        var rect = main.getBoundingClientRect();
        var left = Math.max(0, rect.left), right = Math.min(window.innerWidth, rect.right);
        var top = Math.max(0, rect.top), bottom = Math.min(window.innerHeight, rect.bottom);
        var topbar = document.querySelector('.topbar');
        if (topbar) {
            var topbarRect = topbar.getBoundingClientRect();
            if (topbarRect.bottom > 0 && topbarRect.top < window.innerHeight) {
                top = Math.max(top, Math.min(window.innerHeight, topbarRect.bottom));
            }
        }
        var width = Math.max(0, right - left), height = Math.max(0, bottom - top);
        backdrop.style.left = left + 'px';
        backdrop.style.top = top + 'px';
        backdrop.style.width = width + 'px';
        backdrop.style.height = height + 'px';
        if (drawer) {
            var drawerWidth = Math.max(0, Math.min(620, width));
            drawer.style.left = (right - drawerWidth) + 'px';
            drawer.style.top = top + 'px';
            drawer.style.width = drawerWidth + 'px';
            drawer.style.height = height + 'px';
            drawer.style.maxHeight = height + 'px';
        }
        if (modal) {
            modal.style.left = left + 'px';
            modal.style.top = top + 'px';
            modal.style.width = width + 'px';
            modal.style.height = height + 'px';
            var card = modal.querySelector('.con-proc-modal-card');
            if (card) card.style.maxHeight = Math.max(0, height - 32) + 'px';
        }
    }

    function syncProcurementModalBounds() {
        var isOpen = !!(backdrop && !backdrop.hidden);
        var main = document.getElementById('mainContent');
        if (!isOpen || !main) {
            if (!procurementModalState) return;
            var saved = procurementModalState;
            procurementModalState = null;
            saved.main.classList.remove('con-procurement-modal-open');
            saved.main.style.overflow = saved.overflow;
            saved.main.scrollTop = saved.scrollTop;
            window.removeEventListener('resize', updateProcurementModalBounds);
            window.removeEventListener('scroll', updateProcurementModalBounds, true);
            return;
        }
        if (!procurementModalState) {
            procurementModalState = { main: main, overflow: main.style.overflow, scrollTop: main.scrollTop };
            main.classList.add('con-procurement-modal-open');
            main.style.overflow = 'hidden';
            window.addEventListener('resize', updateProcurementModalBounds);
            window.addEventListener('scroll', updateProcurementModalBounds, true);
        }
        updateProcurementModalBounds();
    }

    /* ======================================================================
     * 4. HTTP + errors
     * ==================================================================== */
    function ApiError(message, status, fields) {
        this.name = 'ApiError'; this.message = message; this.status = status || 0; this.fields = fields || {};
    }
    ApiError.prototype = Object.create(Error.prototype);

    function friendlyStatus(status, data) {
        var msg = data && (data.error || data.message);
        if (msg && typeof msg === 'string' && status < 500 && msg.length < 200) return msg;
        if (status === 401) return 'Your session has expired. Please sign in again.';
        if (status === 403) return 'You do not have permission to do that.';
        if (status === 404) return 'That record could not be found. It may have been removed.';
        if (status === 409) return 'This record changed while you were working. Refresh and try again.';
        if (status === 400 || status === 422) return 'Please check the details and try again.';
        if (status >= 500) return 'Something went wrong on the server. Please try again shortly.';
        return 'The request could not be completed.';
    }

    function csrfHeaders() {
        var m = document.querySelector('meta[name="csrf-token"]');
        return m ? { 'X-CSRFToken': m.getAttribute('content') } : {};
    }

    async function http(method, url, body) {
        var res;
        try {
            var headers = Object.assign({ 'Accept': 'application/json' }, body ? { 'Content-Type': 'application/json' } : {}, csrfHeaders());
            res = await fetch(url, { method: method, credentials: 'same-origin', headers: headers, body: body ? JSON.stringify(body) : undefined });
        } catch (e) {
            throw new ApiError('Cannot reach the server. Check your connection and try again.', 0);
        }
        var text = '', data = null;
        try { text = await res.text(); } catch (e) { text = ''; }
        if (text) { try { data = JSON.parse(text); } catch (e) { data = null; } }
        if (!res.ok) throw new ApiError(friendlyStatus(res.status, data), res.status, data && data.fields);
        if (text && data === null) throw new ApiError('The server sent a response that could not be read.', res.status);
        return data || {};
    }

    // Accept arrays or {key:[...]} / {data:{key:[...]}} / {items:[...]}
    function listOf(res, keys) {
        if (Array.isArray(res)) return res;
        if (!res || typeof res !== 'object') return [];
        var tries = [res, res.data].filter(Boolean);
        for (var t = 0; t < tries.length; t++) {
            if (Array.isArray(tries[t])) return tries[t];
            for (var i = 0; i < keys.length; i++) if (Array.isArray(tries[t][keys[i]])) return tries[t][keys[i]];
            if (Array.isArray(tries[t].items)) return tries[t].items;
        }
        return [];
    }
    function objOf(res, key) {
        if (!res || typeof res !== 'object') return {};
        return res[key] || (res.data && (res.data[key] || res.data)) || res;
    }

    /* ======================================================================
     * 5. Normalisers (tolerate backend naming differences)
     * ==================================================================== */
    function normHistory(h) {
        return (Array.isArray(h) ? h : []).map(function (x) {
            return { at: x.at || x.timestamp || x.created_at || '', event: x.event || x.action || x.message || x.status || '', by: x.by || x.user || x.actor || '' };
        });
    }
    function normMaterial(m) {
        return {
            id: m.id, name: m.name || m.title || 'Material', unit: m.unit || m.uom || '', category: m.category || m.type || '',
            tags: [].concat(m.tags || m.activity_tags || m.phases || []).map(lc),
            default_quantity: m.default_quantity ? num(m.default_quantity) : null,
            stock_on_hand: m.stock_on_hand == null ? null : num(m.stock_on_hand),
            reorder_level: m.reorder_level == null ? null : num(m.reorder_level)
        };
    }
    function normSupplier(s) {
        return {
            id: s.id, name: s.name || s.company_name || 'Supplier', phone: s.phone || s.mobile || '', email: s.email || '',
            payment_terms: s.payment_terms || '', preferred: !!s.preferred, raw: s.materials || s.materials_supplied || []
        };
    }
    function normItem(i) {
        var id = i.item_id != null ? i.item_id : (i.material_id != null ? i.material_id : i.id);
        var mat = byId(state.materials, id);
        return {
            item_type: i.item_type || 'material', item_id: id,
            name: i.name || i.material_name || (mat && mat.name) || 'Material',
            quantity: num(i.quantity != null ? i.quantity : i.qty), unit: i.unit || (mat && mat.unit) || '',
            unit_price: i.unit_price == null ? null : num(i.unit_price)
        };
    }
    function normRequest(r) {
        var id = r.id;
        return {
            id: id, reference: r.reference || r.number || ('MR-' + id), status: lc(r.status || 'submitted'),
            urgent: !!r.urgent, requested_by: r.requested_by || r.created_by || 'Site team',
            activity_id: r.activity_id, activity_name: r.activity_name || actName(r.activity_id),
            note: r.note || '', required_by: r.required_by || '', created_at: r.created_at || '',
            items: (r.items || []).map(normItem), history: normHistory(r.history)
        };
    }
    function normQuote(q) {
        var lp = {};
        if (Array.isArray(q.line_prices)) q.line_prices.forEach(function (l) { lp[String(l.item_id)] = num(l.unit_price); });
        else if (q.line_prices && typeof q.line_prices === 'object') Object.keys(q.line_prices).forEach(function (k) { lp[k] = num(q.line_prices[k]); });
        return {
            id: q.id, request_id: q.request_id, supplier_id: q.supplier_id, status: lc(q.status || 'requested'),
            total: q.total == null ? null : num(q.total), delivery_date: q.delivery_date || '', payment_terms: q.payment_terms || '',
            availability: q.availability || '', note: q.note || '', line_prices: lp, channel: q.channel || '',
            requested_at: q.requested_at || q.created_at || '', history: normHistory(q.history)
        };
    }
    function normOrder(o) {
        return {
            id: o.id, reference: o.reference || o.number || ('PO-' + o.id), request_id: o.request_id, quotation_id: o.quotation_id,
            supplier_id: o.supplier_id, direct_order: !!o.direct_order, status: lc(o.status || 'draft'), expected_date: o.expected_date || '',
            committed_delivery_date: o.committed_delivery_date || '', commitment_note: o.commitment_note || '',
            committed_at: o.committed_at || '', payment_terms: o.payment_terms || '', total: o.total == null ? null : num(o.total),
            note: o.note || '', items: (o.items || []).map(normItem), history: normHistory(o.history), created_at: o.created_at || ''
        };
    }
    function normDelivery(d) {
        return {
            id: d.id, order_id: d.order_id, reference: d.reference || ('DN-' + d.id), status: lc(d.status || 'inspection'),
            received_at: d.received_at || d.created_at || '', delivery_note_ref: d.delivery_note_ref || '',
            condition: d.condition || '', quality: d.quality || '', notes: d.notes || '',
            items: (d.items || []).map(function (i) {
                var b = normItem(i);
                b.received = num(i.received); b.damaged = num(i.damaged); b.rejected = num(i.rejected); b.accepted = num(i.accepted);
                b.over_delivery_action = i.over_delivery_action || ''; b.damaged_action = i.damaged_action || '';
                return b;
            }),
            history: normHistory(d.history)
        };
    }
    function normOverview(o) {
        o = o || {};
        var site = o.site || {}, org = o.organization || {}, proj = o.project || {};
        var acts = o.activities || o.construction_activities || (o.planning && o.planning.activities) || [];
        acts = acts.map(function (a) { return { id: a.id, name: a.name || a.title || 'Activity', phase: a.phase || '', status: lc(a.status || '') }; });
        var cur = o.current_activity_id || (o.current_activity && o.current_activity.id);
        if (cur == null) { var ip = acts.find(function (a) { return /progress|active|current/.test(a.status); }); cur = ip ? ip.id : (acts[0] && acts[0].id); }
        var curAct = byIdIn(acts, cur);
        return {
            site_name: site.name || o.site_name || '', organization_name: org.name || o.organization_name || '',
            structural_system: proj.structural_system || o.structural_system || '', project_type: proj.project_type || o.project_type || '',
            phase: o.current_phase || proj.phase || (curAct && curAct.phase) || '',
            activities: acts, current_activity_id: cur, permissions: o.permissions || null
        };
    }
    function byIdIn(list, id) { return list.find(function (x) { return sameId(x.id, id); }); }
    function actName(id) { var a = byIdIn((state && state.overview.activities) || [], id); return a ? a.name : ''; }

    /* ======================================================================
     * 6. Domain selectors
     * ==================================================================== */
    var supplierName = function (id) { var s = byId(state.suppliers, id); return s ? s.name : 'Supplier'; };
    var reqById = function (id) { return byId(state.requests, id); };
    var orderById = function (id) { return byId(state.orders, id); };
    var quoteById = function (id) { return byId(state.quotations, id); };
    var quotesOf = function (rid) { return state.quotations.filter(function (q) { return sameId(q.request_id, rid); }); };
    var orderOf = function (rid) {
        var os = state.orders.filter(function (o) { return sameId(o.request_id, rid) && o.status !== 'cancelled'; });
        return os[os.length - 1] || null;
    };
    var deliveriesOf = function (oid) { return state.deliveries.filter(function (d) { return sameId(d.order_id, oid); }); };
    var ACTIVE_ORDER = ['draft', 'sent', 'committed', 'partially_delivered'];
    var RECEIVING_ORDER = ['sent', 'committed', 'partially_delivered'];

    // ordered / received / accepted / awaiting inspection / outstanding for each order line.
    function lineSummary(order, excludeDeliveryId) {
        var ds = deliveriesOf(order.id).filter(function (d) { return !sameId(d.id, excludeDeliveryId); });
        return order.items.map(function (it) {
            var received = 0, accepted = 0, rejected = 0, awaiting = 0;
            ds.forEach(function (d) {
                var l = d.items.find(function (x) { return sameId(x.item_id, it.item_id); });
                if (!l) return;
                received += l.received;
                if (d.status === 'inspection') awaiting += l.received;
                else { accepted += l.accepted; rejected += l.rejected; }
            });
            return {
                item_id: it.item_id, name: it.name, unit: it.unit, unit_price: it.unit_price, ordered: it.quantity,
                received: received, accepted: accepted, rejected: rejected, awaiting: awaiting,
                outstanding: Math.max(0, it.quantity - accepted - awaiting), over: Math.max(0, accepted - it.quantity)
            };
        });
    }
    function outstandingLines(order) { return lineSummary(order).filter(function (l) { return l.outstanding > 0; }); }
    function orderTotal(o) {
        if (o.total != null) return o.total;
        var priced = o.items.every(function (i) { return i.unit_price != null; });
        return priced ? o.items.reduce(function (s, i) { return s + i.quantity * i.unit_price; }, 0) : null;
    }
    function quoteLineTotal(q, item) {
        var p = q.line_prices[String(item.item_id)];
        return p == null ? null : p * item.quantity;
    }

    function requestStage(r) {
        if (['rejected', 'cancelled', 'abandoned', 'postponed'].indexOf(r.status) > -1) return -1;
        if (r.status === 'submitted') return 0;
        var o = orderOf(r.id);
        if (o) {
            if (o.status === 'completed') return 6;
            if (o.status === 'partially_delivered' || deliveriesOf(o.id).length) return 5;
            return 4;
        }
        var qs = quotesOf(r.id);
        if (qs.some(function (q) { return q.status === 'received' || q.status === 'selected'; })) return 3;
        if (qs.length) return 2;
        return 1;
    }
    var STAGES = ['Requested', 'Approved', 'Sourcing', 'Quoted', 'Ordered', 'Delivery', 'Completed'];

    /* ======================================================================
     * 7. Status vocabulary (icon + text, never colour alone)
     * ==================================================================== */
    var STATUS = {
        submitted: ['Submitted', 'info', 'fa-paper-plane'], approved: ['Approved', 'success', 'fa-circle-check'],
        rejected: ['Rejected', 'danger', 'fa-circle-xmark'], postponed: ['Postponed', 'warn', 'fa-pause'],
        cancelled: ['Cancelled', 'muted', 'fa-ban'], abandoned: ['Abandoned', 'muted', 'fa-box-archive'],
        requested: ['Awaiting reply', 'info', 'fa-hourglass-half'], received: ['Received', 'success', 'fa-inbox'],
        selected: ['Selected', 'success', 'fa-star'], not_selected: ['Not selected', 'muted', 'fa-minus'],
        draft: ['Draft', 'muted', 'fa-pen'], sent: ['Sent', 'info', 'fa-paper-plane'],
        committed: ['Committed', 'success', 'fa-handshake'], partially_delivered: ['Partially delivered', 'warn', 'fa-truck-ramp-box'],
        completed: ['Completed', 'success', 'fa-flag-checkered'],
        inspection: ['Awaiting inspection', 'warn', 'fa-clipboard-check'], accepted: ['Accepted', 'success', 'fa-circle-check'],
        partial: ['Partially accepted', 'warn', 'fa-circle-half-stroke']
    };
    function badge(status, labelOverride) {
        var s = STATUS[status] || [status, 'muted', 'fa-circle'];
        return '<span class="proc-badge" data-tone="' + s[1] + '">' + ic(s[2]) + ' ' + esc(labelOverride || s[0]) + '</span>';
    }

    /* ======================================================================
     * 8. Quantity-based material suggestions
     * ==================================================================== */
    function stockFor(material) {
        if (!material || material.stock_on_hand == null) return null;
        var demand = 0;
        state.requests.forEach(function (request) {
            if (['submitted', 'approved'].indexOf(request.status) < 0 || orderOf(request.id)) return;
            request.items.forEach(function (item) {
                if (sameId(item.item_id, material.id)) demand += item.quantity;
            });
        });
        var level = material.reorder_level == null ? 0 : material.reorder_level;
        return {
            onHand: material.stock_on_hand,
            requested: demand,
            available: material.stock_on_hand - demand,
            reorderLevel: level
        };
    }

    function quantitySuggestions(limit) {
        return state.materials.map(function (material) {
            var stock = stockFor(material);
            return stock ? { material: material, stock: stock, deficit: Math.max(0, stock.reorderLevel - stock.available) } : null;
        }).filter(function (item) {
            return item && item.stock.available <= item.stock.reorderLevel;
        }).sort(function (a, b) {
            return b.deficit - a.deficit || a.stock.available - b.stock.available;
        }).slice(0, limit || state.materials.length);
    }

    /* ======================================================================
     * 9. Messaging abstraction (SIMULATED until an endpoint exists)
     * ==================================================================== */
    function buildQuotationMessage(o) {
        var org = state.overview.organization_name || 'Our organisation';
        var site = state.overview.site_name || 'our construction site';
        var r = o.request, sup = o.supplier;
        var lines = r.items.map(function (i) { return '• ' + i.name + ' — ' + qtyText(i.quantity, i.unit); });
        var when = o.requiredBy ? fmtDate(o.requiredBy) : '';
        if (o.channel === 'sms') {
            return 'Quotation request from ' + org + ' (' + site + '). Please quote: ' +
                r.items.map(function (i) { return i.name + ' ' + qtyText(i.quantity, i.unit); }).join('; ') + '.' +
                (when ? ' Needed by ' + when + '.' : '') + ' Reply with unit prices, total, availability and delivery date. Ref ' + r.reference + '.';
        }
        return 'Quotation Request\n\nDear ' + sup.name + ',\n\n' +
            'We would like to request a quotation for the following materials for our construction site:\n\n' + lines.join('\n') + '\n\n' +
            'Site:\n' + site + '\n\n' +
            (r.activity_name ? 'Activity:\n' + r.activity_name + '\n\n' : '') +
            'Required delivery:\n' + (when || 'Please advise your earliest available date') + '\n\n' +
            'Please provide your unit prices, total quotation, availability and expected delivery date.\n\n' +
            'Reference: ' + r.reference + '\n\nRegards,\n' + org;
    }
    function buildBalanceMessage(order, supplier) {
        var org = state.overview.organization_name || 'Our organisation';
        var lines = outstandingLines(order).map(function (l) { return '• ' + l.name + ' — ' + qtyText(l.outstanding, l.unit) + ' outstanding'; });
        return 'Balance Delivery Request\n\nDear ' + supplier.name + ',\n\nPurchase order ' + order.reference +
            ' still has the following quantities outstanding:\n\n' + lines.join('\n') +
            '\n\nPlease confirm when the balance will be delivered.\n\nRegards,\n' + org;
    }

    /**
     * Single integration point for supplier communication.
     * Nothing is transmitted unless MESSAGING_ENABLED is true AND the backend implements API.messages.
     * The returned object says so explicitly so the UI never claims a message was sent.
     */
    async function sendSupplierMessage(p) {
        // p: { supplierId, channel, template, requestId, orderId, message, subject }
        if (MESSAGING_ENABLED) {
            var res = await http('POST', API.messages(state.siteId), p);
            return { simulated: false, delivered: !!(res && res.delivered), supplierId: p.supplierId, channel: p.channel };
        }
        await delay(180);
        return { simulated: true, delivered: false, supplierId: p.supplierId, channel: p.channel, template: p.template, at: new Date().toISOString() };
    }
    var CHANNELS = [['sms', 'SMS', 'fa-comment-sms'], ['whatsapp', 'WhatsApp', 'fa-whatsapp'], ['email', 'Email', 'fa-envelope']];
    var channelLabel = function (c) { var x = CHANNELS.find(function (k) { return k[0] === c; }); return x ? x[1] : c; };
    function supplierHasChannel(s, c) { return c === 'email' ? !!s.email : !!s.phone; }

    /* ======================================================================
     * 10. Data loading
     * ==================================================================== */
    var COLLECTIONS = {
        materials: { url: function () { return API.materials(state.siteId); }, keys: ['materials'], norm: normMaterial },
        suppliers: { url: function () { return API.suppliers(state.siteId); }, keys: ['suppliers'], norm: normSupplier },
        requests: { url: function () { return API.requests(state.siteId); }, keys: ['requests'], norm: normRequest },
        quotations: { url: function () { return API.quotations(state.siteId); }, keys: ['quotations'], norm: normQuote },
        orders: { url: function () { return API.orders(state.siteId); }, keys: ['orders'], norm: normOrder },
        deliveries: { url: function () { return API.deliveries(state.siteId); }, keys: ['deliveries'], norm: normDelivery }
    };

    async function fetchCollection(name) {
        var c = COLLECTIONS[name];
        var res = await http('GET', c.url());
        state[name] = listOf(res, c.keys).map(c.norm);
    }

    async function refresh(names) {
        var failed = [];
        await Promise.all(names.map(function (n) {
            return fetchCollection(n).catch(function () { failed.push(n); });
        }));
        if (failed.length) setFlash('warn', 'Some procurement data could not be refreshed (' + failed.join(', ') + '). Showing the last known values.');
    }

    async function loadAll(force) {
        if (state.loading) return;
        state.loading = true; state.error = null; renderAll();
        try {
            var ov = await http('GET', API.overview(state.siteId));
            // materials & suppliers first so request items can resolve names
            state.overview = normOverview(objOf(ov, 'overview'));
            if (state.overview.permissions) state.permissions = Object.assign({}, BASE_PERMISSIONS, state.overview.permissions);
            var hostPerms = window.UOMS_CONSTRUCTION_PERMISSIONS && window.UOMS_CONSTRUCTION_PERMISSIONS.procurement;
            if (hostPerms) state.permissions = Object.assign({}, state.permissions, hostPerms);
            await refresh(['materials', 'suppliers']);
            await refresh(['requests', 'quotations', 'orders', 'deliveries']);
            state.loaded = true;
            await resumeSupplierHandoff();
        } catch (e) {
            state.error = e.message || 'Procurement could not be loaded.';
        } finally {
            state.loading = false; renderAll();
        }
    }

    function ensureLoaded() { if (!state.loaded && !state.loading && !state.error) loadAll(); }

    function openSupplierCreate(requestId, returnType) {
        var context = { siteId: state.siteId, requestId: requestId, returnType: returnType || 'quoteRequest', phase: 'open' };
        try { window.sessionStorage.setItem('constructionProcurementSupplierHandoff', JSON.stringify(context)); } catch (e) { }
        // Suppliers is reached through the People page, so it does not have a
        // dedicated sidebar link. Load its partial directly while preserving
        // the procurement handoff in session storage.
        if (typeof window.loadPage !== 'function') {
            setFlash('error', 'The Suppliers page could not be opened. Please reload and try again.');
            return;
        }
        window.loadPage('/suppliers/', null, 'suppliers');
    }

    async function resumeSupplierHandoff() {
        try {
            var context = JSON.parse(window.sessionStorage.getItem('constructionProcurementSupplierHandoff') || 'null');
            if (!context || context.phase !== 'return' || !sameId(context.siteId, state.siteId)) return;
            window.sessionStorage.removeItem('constructionProcurementSupplierHandoff');
            if (context.requestId != null) {
                if (context.returnType === 'po') openModal('po', { requestId: context.requestId, direct: true, supplierId: context.supplierId });
                else openModal('quoteRequest', { requestId: context.requestId });
            }
        } catch (e) { }
    }

    /* ======================================================================
     * 11. Flash / busy helpers
     * ==================================================================== */
    function setFlash(tone, text) {
        state.flash = { tone: tone, text: text };
        clearTimeout(flashTimer);
        if (tone !== 'error') flashTimer = setTimeout(function () { state.flash = null; renderAttention(); }, CONFIG.flashMs);
        renderAttention();
    }
    function setBtnBusy(btn, on) {
        if (!btn || !btn.isConnected) return;
        btn.disabled = on; btn.classList.toggle('is-busy', on); btn.setAttribute('aria-busy', on ? 'true' : 'false');
    }
    function dialogError(msg) {
        var el = modal && modal.querySelector('[data-dialog-error]');
        if (el) { el.textContent = msg; el.hidden = false; if (el.scrollIntoView) el.scrollIntoView({ block: 'nearest' }); }
        else setFlash('error', msg);
    }
    function clearDialogError() { var el = modal && modal.querySelector('[data-dialog-error]'); if (el) { el.hidden = true; el.textContent = ''; } }

    async function run(btn, key, task) {
        if (state.busy[key]) return null;
        state.busy[key] = true; setBtnBusy(btn, true);
        try { return await task(); }
        catch (e) {
            var msg = (e && e.message) || 'Something went wrong. Please try again.';
            if (modal && !modal.hidden) dialogError(msg); else setFlash('error', msg);
            return null;
        } finally { delete state.busy[key]; setBtnBusy(btn, false); }
    }

    /* ======================================================================
     * 12. Rendering – chrome
     * ==================================================================== */
    function renderAll() { renderChrome(); renderView(); if (state.modal) renderModal(); }

    function renderChrome() {
        renderAttention();
        var counts = {
            requests: state.requests.filter(function (r) { return r.status === 'submitted'; }).length,
            orders: state.orders.filter(function (o) { return ACTIVE_ORDER.indexOf(o.status) > -1; }).length,
            deliveries: state.deliveries.filter(function (d) { return d.status === 'inspection'; }).length
        };
        root.querySelectorAll('.con-proc-tab[data-proc-view]').forEach(function (t) {
            var v = t.dataset.procView, on = v === state.view;
            t.classList.toggle('is-active', on);
            t.setAttribute('aria-selected', on ? 'true' : 'false');
            t.setAttribute('tabindex', on ? '0' : '-1');
            t.id = t.id || ('procTab-' + v);
            var c = t.querySelector('.proc-tab-count'); if (c) c.remove();
            if (counts[v] > 0) {
                var s = document.createElement('span'); s.className = 'proc-tab-count'; s.textContent = counts[v];
                s.setAttribute('aria-label', counts[v] + (v === 'requests' ? ' awaiting approval' : v === 'orders' ? ' in progress' : ' awaiting inspection'));
                t.appendChild(s);
            }
        });
        var view = document.getElementById('procurementView');
        if (view) { view.setAttribute('role', 'tabpanel'); view.setAttribute('aria-labelledby', 'procTab-' + state.view); view.setAttribute('aria-busy', state.loading ? 'true' : 'false'); }
    }

    function renderAttention() {
        var el = document.getElementById('procurementAttention'); if (!el) return;
        var out = '';
        var alert = function (tone, icon, text, extra, role) {
            return '<div class="proc-alert" data-tone="' + tone + '" role="' + (role || 'status') + '">' + ic(icon) + '<span>' + esc(text) + '</span>' + (extra || '') + '</div>';
        };
        if (state.error) out += alert('danger', 'fa-triangle-exclamation', state.error,
            '<button type="button" class="con-btn con-btn-secondary" data-proc-action="refresh">Try again</button>', 'alert');
        if (state.flash) out += alert(state.flash.tone, state.flash.tone === 'success' ? 'fa-circle-check' : state.flash.tone === 'error' ? 'fa-circle-exclamation' : 'fa-circle-info',
            state.flash.text, '<button type="button" class="proc-alert-close" data-proc-action="dismiss-flash" aria-label="Dismiss message">' + ic('fa-xmark') + '</button>',
            state.flash.tone === 'error' ? 'alert' : 'status');
        el.innerHTML = out;
    }

    function renderView() {
        var el = document.getElementById('procurementView'); if (!el) return;
        if (state.loading && !state.loaded) { el.innerHTML = '<div class="proc-skeleton" aria-label="Loading procurement"><span></span><span></span><span></span></div>'; return; }
        if (state.error && !state.loaded) { el.innerHTML = ''; return; }
        var html = ({ overview: viewOverview, requests: viewRequests, orders: viewOrders, deliveries: viewDeliveries, suppliers: viewSuppliers }[state.view] || viewOverview)();
        el.innerHTML = html;
        if (state.highlightId != null && state.view === 'requests') {
            var card = el.querySelector('[data-request-id="' + state.highlightId + '"]');
            if (card) { card.scrollIntoView({ block: 'center', behavior: 'smooth' }); card.focus({ preventScroll: true }); }
            state.highlightId = null;
        }
    }

    function setView(v) { if (VIEWS.indexOf(v) < 0) return; state.view = v; renderChrome(); renderView(); }
    var VIEWS = ['overview', 'requests', 'orders', 'deliveries', 'suppliers'];

    /* ----- small UI builders ----- */
    function btn(o) {
        return '<button type="button" class="con-btn con-btn-' + (o.variant || 'secondary') + (o.cls ? ' ' + o.cls : '') + '" data-proc-action="' + o.action + '"' +
            (o.id != null ? ' data-id="' + esc(o.id) + '"' : '') + (o.extra || '') + '>' + (o.icon ? ic(o.icon) + ' ' : '') + esc(o.label) + '</button>';
    }
    function empty(icon, title, text, action) {
        return '<div class="proc-empty">' + ic(icon) + '<strong>' + esc(title) + '</strong><p>' + esc(text) + '</p>' + (action || '') + '</div>';
    }
    function table(headers, rows, cls) {
        return '<div class="proc-table-wrap"><table class="proc-table ' + (cls || '') + '"><thead><tr>' + headers.map(function (h) { return '<th scope="col">' + esc(h) + '</th>'; }).join('') +
            '</tr></thead><tbody>' + rows.join('') + '</tbody></table></div>';
    }
    function timeline(entries) {
        if (!entries.length) return '<p class="proc-muted">No history recorded yet.</p>';
        return '<ol class="proc-timeline">' + entries.map(function (h) {
            return '<li><time datetime="' + esc(h.at) + '">' + esc(fmtDateTime(h.at)) + '</time><span>' + esc(h.event) + '</span>' + (h.by ? '<small>' + esc(h.by) + '</small>' : '') + '</li>';
        }).join('') + '</ol>';
    }
    function menu(actions) {
        if (!actions.length) return '';
        return '<details class="proc-menu"><summary class="con-btn con-btn-secondary proc-menu-btn" aria-label="More actions">' + ic('fa-ellipsis') + '</summary>' +
            '<div class="proc-menu-list" role="menu">' + actions.map(function (a) {
                return '<button type="button" role="menuitem" data-proc-action="' + a.action + '" data-id="' + esc(a.id) + '"' + (a.extra || '') + '>' + ic(a.icon || 'fa-circle') + ' ' + esc(a.label) + '</button>';
            }).join('') + '</div></details>';
    }
    function filterChips(scope, current, options) {
        return '<div class="proc-filters" role="group" aria-label="Filter">' + options.map(function (o) {
            return '<button type="button" class="proc-filter' + (o[0] === current ? ' is-active' : '') + '" data-proc-action="filter" data-scope="' + scope + '" data-filter="' + o[0] + '" aria-pressed="' + (o[0] === current) + '">' + esc(o[1]) + ' <span>' + o[2] + '</span></button>';
        }).join('') + '</div>';
    }
    function field(label, control, hint) {
        return '<label class="proc-field"><span class="proc-field-label">' + esc(label) + '</span>' + control + (hint ? '<small>' + esc(hint) + '</small>' : '') + '</label>';
    }
    function qtyLines(items, max) {
        var shown = items.slice(0, max || 4);
        return '<ul class="proc-lines">' + shown.map(function (i) {
            return '<li><span>' + esc(i.name) + '</span><span>' + esc(qtyText(i.quantity, i.unit)) + '</span></li>';
        }).join('') + (items.length > shown.length ? '<li class="proc-more">+' + (items.length - shown.length) + ' more</li>' : '') + '</ul>';
    }

    /* ======================================================================
     * 13. Overview
     * ==================================================================== */
    function attentionItems() {
        var a = [], P = function (perm) { return !perm || can(perm); };
        state.deliveries.filter(function (d) { return d.status === 'inspection'; }).forEach(function (d) {
            var o = orderById(d.order_id);
            if (P('canInspectDelivery')) a.push({ tone: 'warn', icon: 'fa-clipboard-check', title: 'Delivery awaiting inspection', detail: (o ? o.reference : 'Order') + ' · ' + supplierName(o && o.supplier_id), action: 'inspect', id: d.id, label: 'Inspect' });
        });
        state.orders.filter(function (o) { return RECEIVING_ORDER.indexOf(o.status) > -1; }).forEach(function (o) {
            var out = outstandingLines(o), due = o.committed_delivery_date || o.expected_date;
            if (!out.length) return;
            var late = isOverdue(due) && !deliveriesOf(o.id).some(function (d) { return d.status === 'inspection'; });
            var text = out.slice(0, 2).map(function (l) { return qtyText(l.outstanding, l.unit) + ' ' + l.name.toLowerCase(); }).join(', ') + (out.length > 2 ? ' +' + (out.length - 2) + ' more' : '') + ' outstanding';
            a.push({ tone: late ? 'danger' : 'info', icon: late ? 'fa-clock' : 'fa-truck-ramp-box', title: text.charAt(0).toUpperCase() + text.slice(1), detail: o.reference + ' · ' + supplierName(o.supplier_id) + (late ? ' · overdue since ' + fmtDate(due) : due ? ' · expected ' + fmtDate(due) : ''), action: 'open-order', id: o.id, label: 'Open order' });
        });
        var awaiting = state.requests.filter(function (r) { return r.status === 'submitted'; });
        if (awaiting.length && can('canApproveRequest')) a.push({ tone: 'warn', icon: 'fa-user-check', title: awaiting.length + (awaiting.length === 1 ? ' request awaiting approval' : ' requests awaiting approval'), detail: awaiting.map(function (r) { return r.reference; }).slice(0, 3).join(', '), action: 'goto', id: 'requests', extra: ' data-filter="awaiting"', label: 'Review' });
        state.requests.filter(function (r) { return r.status === 'approved' && !orderOf(r.id); }).forEach(function (r) {
            var qs = quotesOf(r.id), sel = qs.some(function (q) { return q.status === 'selected'; }), received = qs.some(function (q) { return q.status === 'received'; });
            if (sel) { if (P('canCreatePurchaseOrder')) a.push({ tone: 'info', icon: 'fa-file-invoice', title: 'Supplier selected — create purchase order', detail: r.reference + ' · ' + (r.activity_name || 'Site request'), action: 'create-po', id: r.id, label: 'Create PO' }); }
            else if (received) a.push({ tone: 'info', icon: 'fa-info-circle', title: 'Quotation received — compare supplier offers', detail: r.reference + ' · ' + (r.activity_name || 'Site request'), action: 'compare', id: r.id, label: 'Compare quotes' });
            else if (qs.length) a.push({ tone: 'muted', icon: 'fa-hourglass-half', title: 'Waiting for supplier quotations', detail: r.reference + ' · ' + (r.activity_name || 'Site request'), action: 'open-request', id: r.id, label: 'View request' });
            else a.push({ tone: 'info', icon: 'fa-list-check', title: 'Choose how to source this request', detail: r.reference + ' · ' + (r.activity_name || 'Site request'), action: 'open-request', id: r.id, label: 'Choose path' });
        });
        state.orders.filter(function (o) { return o.status === 'draft'; }).forEach(function (o) { a.push({ tone: 'muted', icon: 'fa-pen', title: 'Purchase order not yet sent', detail: o.reference + ' · ' + supplierName(o.supplier_id), action: 'open-order', id: o.id, label: 'Open order' }); });
        state.orders.filter(function (o) { return o.status === 'sent'; }).forEach(function (o) { a.push({ tone: 'muted', icon: 'fa-handshake', title: 'Awaiting supplier commitment', detail: o.reference + ' · ' + supplierName(o.supplier_id), action: 'commit-order', id: o.id, label: 'Mark committed' }); });
        return a;
    }

    function viewOverview() {
        var reqs = state.requests, ords = state.orders;
        var awaiting = reqs.filter(function (r) { return r.status === 'submitted'; }).length;
        var sourcing = reqs.filter(function (r) { return r.status === 'approved' && !orderOf(r.id); }).length;
        var active = ords.filter(function (o) { return ACTIVE_ORDER.indexOf(o.status) > -1; }).length;
        var insp = state.deliveries.filter(function (d) { return d.status === 'inspection'; }).length;
        var outLines = ords.filter(function (o) { return RECEIVING_ORDER.indexOf(o.status) > -1; }).reduce(function (n, o) { return n + outstandingLines(o).length; }, 0);
        var stat = function (n, label, view, filter, tone) {
            return '<button type="button" class="proc-stat" data-tone="' + (n ? tone : 'muted') + '" data-proc-action="goto" data-id="' + view + '"' + (filter ? ' data-filter="' + filter + '"' : '') + '><strong>' + n + '</strong><span>' + label + '</span></button>';
        };
        var att = attentionItems();
        var lowStock = quantitySuggestions(6);
        return '<div class="proc-overview">' +
            '<section class="proc-stats" aria-label="Procurement summary">' +
            stat(awaiting, 'Awaiting approval', 'requests', 'awaiting', 'warn') + stat(sourcing, 'Being sourced', 'requests', 'active', 'info') +
            stat(active, 'Orders in progress', 'orders', 'active', 'info') + stat(insp, 'Awaiting inspection', 'deliveries', '', 'warn') +
            stat(outLines, 'Outstanding items', 'orders', 'active', outLines ? 'danger' : 'muted') + '</section>' +
            '<section class="proc-panel" aria-labelledby="procAttnTitle"><h3 id="procAttnTitle" class="proc-panel-title">Needs attention</h3>' +
            (att.length ? '<ul class="proc-attention">' + att.map(function (x) {
                return '<li data-tone="' + x.tone + '">' + ic(x.icon) + '<div><strong>' + esc(x.title) + '</strong><small>' + esc(x.detail) + '</small></div>' +
                    '<button type="button" class="con-btn con-btn-secondary" data-proc-action="' + x.action + '" data-id="' + esc(x.id) + '"' + (x.extra || '') + '>' + esc(x.label) + '</button></li>';
            }).join('') + '</ul>' : empty('fa-circle-check', 'Nothing needs attention', 'Requests, orders and deliveries are all up to date.')) + '</section>' +
            '<section class="proc-panel" aria-labelledby="procStockTitle"><h3 id="procStockTitle" class="proc-panel-title">Materials to review</h3>' +
            '<p class="proc-muted">Suggestions are ranked using recorded quantity on hand and reorder levels. Review and add any materials you need; none are selected automatically.</p>' +
            (lowStock.length ? '<ul class="proc-attention">' + lowStock.map(function (item) {
                var material = item.material, stock = item.stock;
                return '<li><i class="fa-solid fa-boxes-stacked" aria-hidden="true"></i><div><strong>' + esc(material.name) + '</strong><small>' +
                    esc(fmtQty(stock.available)) + ' ' + esc(material.unit) + ' available · reorder level ' + esc(fmtQty(stock.reorderLevel)) + '</small></div></li>';
            }).join('') + '</ul>' : '<p class="proc-muted">No materials are at or below their recorded reorder level.</p>') +
            '<button type="button" class="con-btn con-btn-primary" data-proc-action="new-request">' + ic('fa-plus') + ' Request materials</button></section></div>';
    }

    /* ======================================================================
     * 14. Requests
     * ==================================================================== */
    function requestMatches(r, f) {
        var open = ['submitted', 'approved', 'postponed'].indexOf(r.status) > -1 && requestStage(r) < 6;
        if (f === 'active') return open;
        if (f === 'awaiting') return r.status === 'submitted';
        if (f === 'closed') return !open;
        return true;
    }
    function requestActions(r) {
        var primary = [], more = [], st = r.status, order = orderOf(r.id), qs = quotesOf(r.id);
        var rec = qs.filter(function (q) { return q.status === 'received'; }), sel = qs.find(function (q) { return q.status === 'selected'; });
        var editable = !order && ['submitted', 'approved', 'postponed'].indexOf(st) > -1 && can('canCreateRequest');
        if (st === 'submitted' && can('canApproveRequest')) {
            primary.push({ action: 'approve', label: 'Approve', icon: 'fa-check', variant: 'primary' }, { action: 'reject', label: 'Reject', icon: 'fa-xmark' });
        } else if (st === 'approved') {
            if (order) primary.push({ action: 'open-order', id: order.id, label: 'View order', icon: 'fa-file-invoice', variant: 'primary' });
            else if (sel && can('canCreatePurchaseOrder')) primary.push({ action: 'create-po', label: 'Create purchase order', icon: 'fa-file-invoice', variant: 'primary' });
            else if (rec.length && can('canViewSupplierPrices')) primary.push({ action: 'compare', id: r.id, label: 'Compare quotations', icon: 'fa-scale-balanced', variant: 'primary' });
            else if (!qs.length) {
                if (can('canRequestQuotation')) primary.push({ action: 'quote-request', label: 'Request quotation', icon: 'fa-file-circle-question', variant: 'secondary' });
                if (can('canCreatePurchaseOrder')) primary.push({ action: 'create-direct-po', label: 'Create order directly', icon: 'fa-file-invoice', variant: 'primary' });
            }
        } else if (st === 'postponed' && can('canCreateRequest')) {
            primary.push({ action: 'resume', label: 'Resume', icon: 'fa-play', variant: 'primary' });
        }
        if (st === 'approved' && !order && !sel && qs.length && can('canRequestQuotation')) more.push({ action: 'quote-request', id: r.id, label: 'Ask another supplier', icon: 'fa-envelope-open-text' });
        if (editable) more.push({ action: 'edit-request', id: r.id, label: 'Edit items', icon: 'fa-pen' });
        if (can('canCreateRequest') && ['submitted', 'approved'].indexOf(st) > -1) more.push({ action: 'toggle-urgent', id: r.id, label: r.urgent ? 'Remove urgent flag' : 'Mark urgent', icon: 'fa-bolt' });
        if (editable && st !== 'postponed') more.push({ action: 'postpone', id: r.id, label: 'Postpone', icon: 'fa-pause' });
        if (editable) more.push({ action: 'cancel-request', id: r.id, label: 'Cancel request', icon: 'fa-ban' });
        if (st === 'approved' && !order && can('canCreateRequest')) more.push({ action: 'abandon', id: r.id, label: 'Abandon', icon: 'fa-box-archive' });
        if (can('canCreateRequest')) more.push({ action: 'duplicate', id: r.id, label: 'Duplicate', icon: 'fa-copy' });
        return { primary: primary, more: more };
    }

    function viewRequests() {
        var f = state.filters.requests, all = state.requests;
        var cnt = function (k) { return all.filter(function (r) { return requestMatches(r, k); }).length; };
        var list = all.filter(function (r) { return requestMatches(r, f); }).sort(function (a, b) {
            return (b.urgent - a.urgent) || (dateOf(b.created_at) || 0) - (dateOf(a.created_at) || 0);
        });
        return '<div class="proc-toolbar">' + filterChips('requests', f, [['active', 'Active', cnt('active')], ['awaiting', 'Awaiting approval', cnt('awaiting')], ['closed', 'Closed', cnt('closed')], ['all', 'All', all.length]]) + '</div>' +
            (list.length ? '<div class="proc-list">' + list.map(requestCard).join('') + '</div>'
                : empty('fa-clipboard-list', all.length ? 'No requests in this filter' : 'No material requests yet', all.length ? 'Try another filter.' : 'Request what the site needs and it will appear here.',
                    can('canCreateRequest') ? btn({ action: 'new-request', label: 'Request materials', icon: 'fa-plus', variant: 'primary' }) : ''));
    }

    function requestCard(r) {
        var acts = requestActions(r), stage = requestStage(r), qs = quotesOf(r.id);
        var stageText = stage < 0 ? '' : STAGES[stage] + (stage === 2 ? ' · ' + qs.filter(function (q) { return q.status === 'received'; }).length + '/' + qs.length + ' replies' : '');
        return '<article class="proc-card' + (state.highlightId === r.id ? ' is-new' : '') + '" data-request-id="' + esc(r.id) + '" tabindex="-1">' +
            '<header class="proc-card-head"><div><span class="proc-ref">' + esc(r.reference) + '</span><h3 class="proc-card-title">' + esc(r.activity_name || 'General site request') + '</h3></div>' +
            '<div class="proc-badges">' + (r.urgent ? '<span class="proc-badge" data-tone="danger">' + ic('fa-bolt') + ' Urgent</span>' : '') + badge(r.status) + '</div></header>' +
            qtyLines(r.items, 4) +
            '<dl class="proc-meta"><div><dt>Requested by</dt><dd>' + esc(r.requested_by) + '</dd></div><div><dt>Activity</dt><dd>' + esc(r.activity_name || '—') + '</dd></div>' +
            (stageText ? '<div><dt>Progress</dt><dd>' + esc(stageText) + '</dd></div>' : '') + '<div><dt>Created</dt><dd>' + esc(fmtDate(r.created_at)) + '</dd></div></dl>' +
            '<footer class="proc-card-actions">' + acts.primary.map(function (a) { return btn({ action: a.action, id: a.id != null ? a.id : r.id, label: a.label, icon: a.icon, variant: a.variant }); }).join('') +
            btn({ action: 'open-request', id: r.id, label: 'Open', icon: 'fa-arrow-up-right-from-square' }) + menu(acts.more) + '</footer></article>';
    }

    /* ======================================================================
     * 15. Orders
     * ==================================================================== */
    function orderActions(o) {
        var a = [], hasInsp = deliveriesOf(o.id).some(function (d) { return d.status === 'inspection'; }), out = outstandingLines(o).length;
        if (o.status === 'draft') a.push({ action: 'send-order', label: 'Send to supplier', icon: 'fa-paper-plane', variant: 'primary' });
        if (o.status === 'sent') a.push({ action: 'commit-order', label: 'Mark committed', icon: 'fa-handshake', variant: 'primary' });
        if (hasInsp && can('canInspectDelivery')) { var d = deliveriesOf(o.id).find(function (x) { return x.status === 'inspection'; }); a.push({ action: 'inspect', id: d.id, label: 'Inspect delivery', icon: 'fa-clipboard-check', variant: 'primary' }); }
        if (RECEIVING_ORDER.indexOf(o.status) > -1 && can('canReceiveDelivery') && !hasInsp && out) a.push({ action: 'receive', label: 'Record delivery', icon: 'fa-truck-ramp-box', variant: o.status === 'sent' ? 'secondary' : 'primary' });
        if (o.status === 'partially_delivered' && out && can('canContactSupplier')) a.push({ action: 'request-balance', label: 'Request balance', icon: 'fa-envelope' });
        return a;
    }
    function orderMore(o) {
        var m = [];
        if (o.status === 'partially_delivered') m.push({ action: 'close-order', id: o.id, label: 'Close with shortage', icon: 'fa-flag-checkered' });
        if (['draft', 'sent', 'committed'].indexOf(o.status) > -1 && !deliveriesOf(o.id).length) m.push({ action: 'cancel-order', id: o.id, label: 'Cancel order', icon: 'fa-ban' });
        return m;
    }
    function viewOrders() {
        var f = state.filters.orders, all = state.orders;
        var match = function (o, k) { return k === 'all' ? true : k === 'active' ? ACTIVE_ORDER.indexOf(o.status) > -1 : ACTIVE_ORDER.indexOf(o.status) < 0; };
        var cnt = function (k) { return all.filter(function (o) { return match(o, k); }).length; };
        var list = all.filter(function (o) { return match(o, f); }).slice().reverse();
        return '<div class="proc-toolbar">' + filterChips('orders', f, [['active', 'In progress', cnt('active')], ['done', 'Completed / cancelled', cnt('done')], ['all', 'All', all.length]]) + '</div>' +
            (list.length ? '<div class="proc-list">' + list.map(orderCard).join('') + '</div>'
                : empty('fa-file-invoice', all.length ? 'No orders in this filter' : 'No purchase orders yet', all.length ? 'Try another filter.' : 'Create an order from any approved request, with or without a quotation.'));
    }
    function orderCard(o) {
        var lines = lineSummary(o), ord = lines.reduce(function (s, l) { return s + l.ordered; }, 0), acc = lines.reduce(function (s, l) { return s + Math.min(l.accepted, l.ordered); }, 0);
        var pct = ord ? Math.round(acc / ord * 100) : 0, due = o.committed_delivery_date || o.expected_date;
        var acts = orderActions(o);
        return '<article class="proc-card" data-order-id="' + esc(o.id) + '"><header class="proc-card-head"><div><span class="proc-ref">' + esc(o.reference) + '</span><h3 class="proc-card-title">' + esc(supplierName(o.supplier_id)) + '</h3></div>' +
            '<div class="proc-badges">' + badge(o.status) + '</div></header>' +
            '<ul class="proc-lines">' + lines.slice(0, 4).map(function (l) {
                return '<li><span>' + esc(l.name) + '</span><span>' + esc(qtyText(l.ordered, l.unit)) + (l.outstanding > 0 && l.accepted > 0 ? ' · <em>' + esc(fmtQty(l.outstanding)) + ' outstanding</em>' : '') + '</span></li>';
            }).join('') + (lines.length > 4 ? '<li class="proc-more">+' + (lines.length - 4) + ' more</li>' : '') + '</ul>' +
            '<div class="proc-progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + pct + '" aria-label="Accepted so far"><span style="width:' + pct + '%"></span></div>' +
            '<dl class="proc-meta"><div><dt>Order type</dt><dd>' + (o.direct_order ? '<span class="proc-badge" data-tone="warn">Direct · no quotation</span>' : 'Quotation-backed') + '</dd></div><div><dt>Expected</dt><dd>' + esc(fmtDate(due)) + (isOverdue(due) && ACTIVE_ORDER.indexOf(o.status) > -1 ? ' <span class="proc-badge" data-tone="danger">' + ic('fa-clock') + ' Overdue</span>' : '') + '</dd></div>' +
            '<div><dt>Supplier commitment</dt><dd>' + (o.status === 'draft' ? 'Not sent' : o.status === 'sent' ? 'Awaiting' : o.status === 'cancelled' ? '—' : 'Committed') + '</dd></div>' +
            '<div><dt>Accepted</dt><dd>' + pct + '%</dd></div><div><dt>Total</dt><dd>' + esc(priceText(orderTotal(o))) + '</dd></div></dl>' +
            '<footer class="proc-card-actions">' + acts.map(function (a) { return btn({ action: a.action, id: a.id != null ? a.id : o.id, label: a.label, icon: a.icon, variant: a.variant }); }).join('') +
            btn({ action: 'open-order', id: o.id, label: 'Open', icon: 'fa-arrow-up-right-from-square' }) + menu(orderMore(o)) + '</footer></article>';
    }

    /* ======================================================================
     * 16. Deliveries
     * ==================================================================== */
    function viewDeliveries() {
        var insp = state.deliveries.filter(function (d) { return d.status === 'inspection'; });
        var expected = state.orders.filter(function (o) { return RECEIVING_ORDER.indexOf(o.status) > -1 && outstandingLines(o).length; });
        var recent = state.deliveries.filter(function (d) { return d.status !== 'inspection'; }).slice().reverse().slice(0, 8);
        var html = '';
        if (insp.length) html += '<section class="proc-section"><h3 class="proc-panel-title">Awaiting inspection</h3><div class="proc-list">' + insp.map(deliveryCard).join('') + '</div></section>';
        html += '<section class="proc-section"><h3 class="proc-panel-title">Expected deliveries</h3>' +
            (expected.length ? '<div class="proc-list">' + expected.map(expectedCard).join('') + '</div>' : empty('fa-truck', 'No deliveries expected', 'Deliveries appear here once an order is sent to a supplier.')) + '</section>';
        if (recent.length) html += '<section class="proc-section"><h3 class="proc-panel-title">Recent deliveries</h3><div class="proc-list">' + recent.map(deliveryCard).join('') + '</div></section>';
        return html;
    }
    function expectedCard(o) {
        var due = o.committed_delivery_date || o.expected_date, lines = outstandingLines(o), late = isOverdue(due);
        var status = o.status === 'sent' ? ['Awaiting supplier commitment', 'warn', 'fa-hourglass-half'] : o.status === 'partially_delivered' ? ['Balance outstanding', 'warn', 'fa-truck-ramp-box'] : ['Awaiting delivery', 'info', 'fa-truck'];
        var hasInsp = deliveriesOf(o.id).some(function (d) { return d.status === 'inspection'; });
        return '<article class="proc-card" data-order-id="' + esc(o.id) + '"><header class="proc-card-head"><div><span class="proc-ref">' + esc(o.reference) + '</span><h3 class="proc-card-title">' + esc(supplierName(o.supplier_id)) + '</h3></div>' +
            '<div class="proc-badges">' + (late ? '<span class="proc-badge" data-tone="danger">' + ic('fa-clock') + ' Overdue</span>' : '') +
            '<span class="proc-badge" data-tone="' + status[1] + '">' + ic(status[2]) + ' ' + status[0] + '</span></div></header>' +
            '<dl class="proc-meta"><div><dt>Expected</dt><dd>' + esc(fmtDate(due)) + '</dd></div></dl>' +
            '<ul class="proc-lines">' + lines.map(function (l) { return '<li><span>' + esc(l.name) + '</span><span>' + esc(qtyText(l.outstanding, l.unit)) + (l.accepted ? ' <em>of ' + esc(fmtQty(l.ordered)) + '</em>' : '') + '</span></li>'; }).join('') + '</ul>' +
            '<footer class="proc-card-actions">' + (can('canReceiveDelivery') && !hasInsp ? btn({ action: 'receive', id: o.id, label: 'Record delivery', icon: 'fa-truck-ramp-box', variant: 'primary' }) : '') +
            btn({ action: 'open-order', id: o.id, label: 'View order' }) + '</footer></article>';
    }
    function deliveryCard(d) {
        var o = orderById(d.order_id);
        return '<article class="proc-card" data-delivery-id="' + esc(d.id) + '"><header class="proc-card-head"><div><span class="proc-ref">' + esc(o ? o.reference : 'Order') + ' · ' + esc(d.reference) + '</span><h3 class="proc-card-title">' + esc(supplierName(o && o.supplier_id)) + '</h3></div>' +
            '<div class="proc-badges">' + badge(d.status) + '</div></header>' +
            '<ul class="proc-lines">' + d.items.map(function (i) {
                return '<li><span>' + esc(i.name) + '</span><span>Received ' + esc(fmtQty(i.received)) + (i.damaged ? ' · <em>' + esc(fmtQty(i.damaged)) + ' damaged</em>' : '') + (d.status !== 'inspection' ? ' · accepted ' + esc(fmtQty(i.accepted)) : '') + '</span></li>';
            }).join('') + '</ul><dl class="proc-meta"><div><dt>Received</dt><dd>' + esc(fmtDateTime(d.received_at)) + '</dd></div></dl>' +
            '<footer class="proc-card-actions">' + (d.status === 'inspection' && can('canInspectDelivery') ? btn({ action: 'inspect', id: d.id, label: 'Inspect', icon: 'fa-clipboard-check', variant: 'primary' }) : '') +
            btn({ action: 'open-delivery', id: d.id, label: 'Open' }) + '</footer></article>';
    }

    /* ======================================================================
     * 17. Suppliers
     * ==================================================================== */
    function supplierMaterialNames(s) {
        return uniq((s.raw || []).map(function (x) {
            if (x && typeof x === 'object') return x.name || (byId(state.materials, x.id || x.item_id) || {}).name;
            var m = byId(state.materials, x); return m ? m.name : (isNaN(x) ? String(x) : null);
        }).filter(Boolean));
    }
    function supplierSupplies(s, item) {
        return (s.raw || []).some(function (x) {
            if (x && typeof x === 'object') return sameId(x.id || x.item_id, item.item_id) || lc(x.name) === lc(item.name);
            return sameId(x, item.item_id) || lc(x) === lc(item.name);
        });
    }
    function viewSuppliers() {
        if (!state.suppliers.length) return empty('fa-store', 'No suppliers found', 'Add suppliers in the UOMS supplier-management module and they will be available here.');
        return '<div class="proc-list proc-grid">' + state.suppliers.map(function (s) {
            var qs = state.quotations.filter(function (q) { return sameId(q.supplier_id, s.id) && (q.status === 'requested' || q.status === 'received'); }).length;
            var os = state.orders.filter(function (o) { return sameId(o.supplier_id, s.id) && ACTIVE_ORDER.indexOf(o.status) > -1; });
            var ds = state.deliveries.filter(function (d) { var o = orderById(d.order_id); return o && sameId(o.supplier_id, s.id); }).length;
            var mats = supplierMaterialNames(s);
            return '<article class="proc-card" data-supplier-id="' + esc(s.id) + '"><header class="proc-card-head"><div><h3 class="proc-card-title">' + esc(s.name) + '</h3></div>' + (s.preferred ? '<span class="proc-badge" data-tone="success">' + ic('fa-star') + ' Preferred</span>' : '') + '</header>' +
                '<dl class="proc-meta"><div><dt>Phone</dt><dd>' + esc(s.phone || '—') + '</dd></div><div><dt>Email</dt><dd>' + esc(s.email || '—') + '</dd></div><div><dt>Payment terms</dt><dd>' + esc(s.payment_terms || '—') + '</dd></div></dl>' +
                (mats.length ? '<p class="proc-muted proc-small">Supplies: ' + esc(mats.slice(0, 5).join(', ')) + (mats.length > 5 ? ' +' + (mats.length - 5) + ' more' : '') + '</p>' : '') +
                '<ul class="proc-counters"><li><strong>' + qs + '</strong> active quotations</li><li><strong>' + os.length + '</strong> open orders</li><li><strong>' + ds + '</strong> deliveries</li></ul>' +
                '<footer class="proc-card-actions">' + (can('canRequestQuotation') ? btn({ action: 'supplier-quote', id: s.id, label: 'Request quotation', icon: 'fa-envelope-open-text', variant: 'primary' }) : '') +
                btn({ action: 'view-supplier', id: s.id, label: 'View supplier' }) + (can('canContactSupplier') ? btn({ action: 'contact', id: s.id, label: 'Contact', icon: 'fa-phone' }) : '') + '</footer></article>';
        }).join('') + '</div>';
    }

    /* ======================================================================
     * 18. Modal infrastructure
     * ==================================================================== */
    function openModal(type, params, back) {
        if (modal.hidden) lastFocus = document.activeElement;
        state.modal = { type: type, params: params || {}, back: back || null };
        renderModal(); modal.hidden = false; backdrop.hidden = false; syncProcurementModalBounds();
        var f = modal.querySelector('.con-proc-modal-body [autofocus], .con-proc-modal-body input:not([type=hidden]), .con-proc-modal-body textarea, .con-proc-modal-body button');
        (f || modal.querySelector('[data-proc-close="modal"]')).focus({ preventScroll: true });
    }
    function closeModal() {
        if (!modal || modal.hidden) return;
        modal.hidden = true; state.modal = null;
        if (drawer.getAttribute('aria-hidden') !== 'false') backdrop.hidden = true;
        syncProcurementModalBounds();
        if (lastFocus && lastFocus.isConnected) lastFocus.focus({ preventScroll: true });
    }
    function goBack() {
        var b = state.modal && state.modal.back;
        if (b) openModal(b.type, b.params, b.back); else closeModal();
    }
    function here() { return state.modal ? { type: state.modal.type, params: state.modal.params, back: state.modal.back } : null; }

    function renderModal() {
        var m = state.modal; if (!m) return;
        var R = MODALS[m.type]; if (!R) { closeModal(); return; }
        var out = R(m.params);
        if (!out) { closeModal(); return; }
        var head = document.getElementById('procDetailHeading'), body = document.getElementById('procDetailBody');
        head.innerHTML = '<span class="con-eyebrow">' + esc(out.eyebrow || 'Procurement') + '</span><h3 id="procDetailTitle">' + esc(out.title) + '</h3>' + (out.sub || '');
        modal.setAttribute('aria-labelledby', 'procDetailTitle');
        body.innerHTML = (m.back ? '<button type="button" class="proc-back" data-proc-action="modal-back">' + ic('fa-arrow-left') + ' Back</button>' : '') + out.body +
            '<div class="proc-inline-error" data-dialog-error role="alert" hidden></div>' + (out.footer ? '<div class="proc-dialog-foot">' + out.footer + '</div>' : '');
        if (out.after) out.after(body);
    }

    var MODALS = {};

    MODALS.materialPicker = function () {
        var selected = function (id) { return state.draft && state.draft.items.some(function (item) { return sameId(item.item_id, id); }); };
        var materials = state.materials.slice().sort(function (a, b) { return a.name.localeCompare(b.name); });
        return {
            eyebrow: 'Material catalog', title: 'Choose materials for this request',
            body: materials.length ? '<ul class="proc-rows">' + materials.map(function (material) {
                return '<li><div><strong>' + esc(material.name) + '</strong><small>' + esc(material.category) + ' · ' + esc(material.unit) + '</small></div>' +
                    (selected(material.id) ? '<span class="proc-muted">Added</span>' : btn({ action: 'add-draft-material', id: material.id, label: 'Add', icon: 'fa-plus' })) + '</li>';
            }).join('') + '</ul>' : '<p class="proc-muted">No materials are available in the organization catalog yet.</p>',
            footer: btn({ action: 'modal-close', label: 'Done', variant: 'primary' })
        };
    };

    MODALS.supplierPicker = function (p) {
        var rows = state.suppliers.slice().sort(function (a, b) {
            var request = reqById(p.requestId), am = request ? request.items.filter(function (item) { return supplierSupplies(a, item); }).length : 0;
            var bm = request ? request.items.filter(function (item) { return supplierSupplies(b, item); }).length : 0;
            return bm - am || Number(b.preferred) - Number(a.preferred) || a.name.localeCompare(b.name);
        });
        return {
            eyebrow: 'Organization suppliers', title: 'Select a supplier',
            body: rows.length ? '<label class="proc-field"><span class="proc-field-label">Sort suppliers</span><select class="proc-input" data-supplier-picker-sort><option value="relevance">Best material match</option><option value="name">Name A to Z</option><option value="preferred">Preferred first</option></select></label><ul class="proc-supplier-pick" data-supplier-picker-list>' + rows.map(function (s) {
                var matchCount = reqById(p.requestId).items.filter(function (item) { return supplierSupplies(s, item); }).length;
                return '<li data-supplier-name="' + esc(s.name.toLowerCase()) + '" data-supplier-rank="' + matchCount + '" data-supplier-preferred="' + (s.preferred ? '1' : '0') + '"><span><strong>' + esc(s.name) + (s.preferred ? ' <span class="proc-badge" data-tone="success">Preferred</span>' : '') +
                    '<small>' + esc([s.phone, s.email].filter(Boolean).join(' · ') || 'No contact details') + ' · ' + esc(s.payment_terms || 'Terms not set') + '</small></span>' +
                    (s.phone ? '<a class="proc-call-supplier" href="tel:' + esc(s.phone.replace(/[^+0-9]/g, '')) + '">' + ic('fa-phone') + ' Call</a>' : '') +
                    btn({ action: 'select-po-supplier', id: s.id, label: 'Select', variant: 'primary' }) + '</li>';
            }).join('') + '</ul>' : '<p class="proc-muted">No active suppliers are available for Construction.</p>',
            footer: btn({ action: 'add-supplier', id: p.requestId, label: 'Add supplier', icon: 'fa-plus', extra: ' data-return-type="po"' }) + btn({ action: 'modal-close', label: 'Cancel' })
        };
    };

    /* ---- Request detail ---- */
    MODALS.request = function (p) {
        var r = reqById(p.id); if (!r) return null;
        var order = orderOf(r.id), qs = quotesOf(r.id), stage = requestStage(r), acts = requestActions(r), sel = qs.find(function (q) { return q.status === 'selected'; });
        var stepper = stage < 0 ? '<p class="proc-muted">This request is ' + esc(STATUS[r.status] ? STATUS[r.status][0].toLowerCase() : r.status) + '.</p>' :
            '<ol class="proc-stepper">' + STAGES.map(function (s, i) {
                return '<li class="' + (i < stage ? 'is-done' : i === stage ? 'is-current' : '') + '"' + (i === stage ? ' aria-current="step"' : '') + '><span>' + (i < stage ? ic('fa-check') : i + 1) + '</span>' + esc(s) + '</li>';
            }).join('') + '</ol>';
        var items = table(order ? ['Item', 'Requested', 'Ordered', 'Accepted', 'Outstanding'] : ['Item', 'Requested'], r.items.map(function (i) {
            var l = order && lineSummary(order).find(function (x) { return sameId(x.item_id, i.item_id); });
            return '<tr><th scope="row" data-label="Item">' + esc(i.name) + '</th><td data-label="Requested">' + esc(qtyText(i.quantity, i.unit)) + '</td>' +
                (order ? '<td data-label="Ordered">' + (l ? esc(fmtQty(l.ordered)) : '—') + '</td><td data-label="Accepted">' + (l ? esc(fmtQty(l.accepted)) : '—') + '</td><td data-label="Outstanding">' + (l ? (l.outstanding > 0 ? '<strong class="proc-out">' + esc(fmtQty(l.outstanding)) + '</strong>' : '0') : '—') + '</td>' : '') + '</tr>';
        }), 'is-stacked');
        var quotes = qs.length ? '<ul class="proc-rows">' + qs.map(function (q) {
            return '<li><div><strong>' + esc(supplierName(q.supplier_id)) + '</strong><small>' + (q.status === 'requested' ? 'Requested ' + esc(fmtDate(q.requested_at)) + (q.channel ? ' via ' + esc(channelLabel(q.channel)) : '') : esc(priceText(q.total)) + ' · delivery ' + esc(fmtDate(q.delivery_date))) + '</small></div>' + badge(q.status) +
                (q.status === 'requested' && can('canRequestQuotation') ? btn({ action: 'record-quote', id: q.id, label: 'Record quotation', icon: 'fa-pen-to-square' }) : '') + '</li>';
        }).join('') + '</ul>' : '<p class="proc-muted">' + (r.status === 'approved' ? 'No suppliers have been asked to quote yet.' : 'Sourcing starts once the request is approved.') + '</p>';
        var orderBlock = order ? '<div class="proc-rows"><li><div><strong>' + esc(order.reference) + ' · ' + esc(supplierName(order.supplier_id)) + '</strong><small>Expected ' + esc(fmtDate(order.committed_delivery_date || order.expected_date)) + ' · ' + esc(priceText(orderTotal(order))) + '</small></div>' + badge(order.status) + btn({ action: 'open-order', id: order.id, label: 'Open order' }) + '</li></div>' : '<p class="proc-muted">No purchase order yet.</p>';
        var ds = order ? deliveriesOf(order.id) : [];
        var delBlock = ds.length ? '<ul class="proc-rows">' + ds.map(function (d) {
            return '<li><div><strong>' + esc(d.reference) + '</strong><small>Received ' + esc(fmtDateTime(d.received_at)) + '</small></div>' + badge(d.status) + btn({ action: 'open-delivery', id: d.id, label: 'Open' }) + '</li>';
        }).join('') + '</ul>' : '<p class="proc-muted">No deliveries recorded.</p>';
        var hist = r.history.map(function (h) { return h; })
            .concat([].concat.apply([], qs.map(function (q) { return q.history.map(function (h) { return { at: h.at, by: h.by, event: supplierName(q.supplier_id) + ': ' + h.event }; }); })))
            .concat(order ? order.history.map(function (h) { return { at: h.at, by: h.by, event: order.reference + ': ' + h.event }; }) : [])
            .concat([].concat.apply([], ds.map(function (d) { return d.history.map(function (h) { return { at: h.at, by: h.by, event: d.reference + ': ' + h.event }; }); })))
            .sort(function (a, b) { return (dateOf(a.at) || 0) - (dateOf(b.at) || 0); });
        return {
            eyebrow: 'Material request', title: r.reference + ' · ' + (r.activity_name || 'General site request'),
            sub: (r.status === 'approved' && !order && !sel && !qs.length ? '<p class="proc-muted">Choose a sourcing path: request quotations to compare supplier offers, or create a direct order if price and availability are already confirmed.</p>' : '') + '<div class="proc-badges">' + (r.urgent ? '<span class="proc-badge" data-tone="danger">' + ic('fa-bolt') + ' Urgent</span>' : '') + badge(r.status) + '</div>',
            body: '<div class="proc-detail-actions">' + acts.primary.map(function (a) { return btn({ action: a.action, id: a.id != null ? a.id : r.id, label: a.label, icon: a.icon, variant: a.variant }); }).join('') + menu(acts.more) + '</div>' +
                '<section class="proc-section">' + stepper + '</section>' +
                '<section class="proc-section"><h4>Request</h4><dl class="proc-meta"><div><dt>Requested by</dt><dd>' + esc(r.requested_by) + '</dd></div><div><dt>Activity</dt><dd>' + esc(r.activity_name || '—') + '</dd></div><div><dt>Status</dt><dd>' + esc((STATUS[r.status] || [r.status])[0]) + '</dd></div><div><dt>Created</dt><dd>' + esc(fmtDateTime(r.created_at)) + '</dd></div>' + (r.note ? '<div class="is-wide"><dt>Note</dt><dd>' + esc(r.note) + '</dd></div>' : '') + '</dl></section>' +
                '<section class="proc-section"><h4>Items' + (order ? ' and outstanding quantities' : '') + '</h4>' + items + '</section>' +
                '<section class="proc-section"><h4>Supplier sourcing and quotations</h4>' + quotes + '</section>' +
                '<section class="proc-section"><h4>Order</h4>' + orderBlock + '</section>' +
                '<section class="proc-section"><h4>Deliveries</h4>' + delBlock + '</section>' +
                '<section class="proc-section"><h4>History</h4>' + timeline(hist) + '</section>'
        };
    };

    /* ---- Order detail ---- */
    MODALS.order = function (p) {
        var o = orderById(p.id); if (!o) return null;
        var lines = lineSummary(o), ds = deliveriesOf(o.id), acts = orderActions(o), req = reqById(o.request_id);
        var committed = ['committed', 'partially_delivered', 'completed'].indexOf(o.status) > -1;
        var recon = table(['Item', 'Ordered', 'Received', 'Accepted', 'To inspect', 'Outstanding'], lines.map(function (l) {
            return '<tr><th scope="row" data-label="Item">' + esc(l.name) + '</th><td data-label="Ordered">' + esc(fmtQty(l.ordered)) + '</td><td data-label="Received">' + esc(fmtQty(l.received)) + '</td><td data-label="Accepted">' + esc(fmtQty(l.accepted)) + '</td><td data-label="To inspect">' + esc(fmtQty(l.awaiting)) + '</td><td data-label="Outstanding">' + (l.outstanding > 0 ? '<strong class="proc-out">' + esc(fmtQty(l.outstanding)) + '</strong>' : '0') + (l.over ? ' <span class="proc-badge" data-tone="warn">+' + esc(fmtQty(l.over)) + ' over</span>' : '') + '</td></tr>';
        }), 'is-stacked');
        return {
            eyebrow: o.direct_order ? 'Direct purchase order' : 'Purchase order', title: o.reference + ' · ' + supplierName(o.supplier_id), sub: '<div class="proc-badges">' + badge(o.status) + (o.direct_order ? '<span class="proc-badge" data-tone="warn">No quotation</span>' : '') + '</div>',
            body: '<div class="proc-detail-actions">' + acts.map(function (a) { return btn({ action: a.action, id: a.id != null ? a.id : o.id, label: a.label, icon: a.icon, variant: a.variant }); }).join('') + menu(orderMore(o)) + '</div>' +
                '<section class="proc-section"><div class="proc-commit" data-state="' + (committed ? 'yes' : 'no') + '">' + ic(committed ? 'fa-handshake' : 'fa-hourglass-half') + '<div><strong>' +
                (committed ? 'Supplier has committed to deliver' : o.status === 'draft' ? 'Not yet sent to supplier' : o.status === 'cancelled' ? 'Order cancelled' : 'Awaiting supplier commitment') + '</strong><small>' +
                (committed ? 'Delivery by ' + esc(fmtDate(o.committed_delivery_date || o.expected_date)) + (o.commitment_note ? ' · ' + esc(o.commitment_note) : '') : 'Expected ' + esc(fmtDate(o.expected_date))) + '</small></div></div></section>' +
                '<section class="proc-section"><h4>Order</h4><dl class="proc-meta"><div><dt>Order type</dt><dd>' + (o.direct_order ? 'Direct order — no quotation attached' : 'Based on supplier quotation') + '</dd></div><div><dt>Supplier</dt><dd>' + esc(supplierName(o.supplier_id)) + '</dd></div><div><dt>Request</dt><dd>' + (req ? '<button type="button" class="proc-link" data-proc-action="open-request" data-id="' + esc(req.id) + '">' + esc(req.reference) + '</button>' : '—') + '</dd></div><div><dt>Payment terms</dt><dd>' + esc(o.payment_terms || '—') + '</dd></div><div><dt>Total</dt><dd>' + esc(priceText(orderTotal(o))) + '</dd></div>' + (o.note ? '<div class="is-wide"><dt>Note</dt><dd>' + esc(o.note) + '</dd></div>' : '') + '</dl></section>' +
                '<section class="proc-section"><h4>Expected vs received</h4>' + recon + '</section>' +
                '<section class="proc-section"><h4>Deliveries</h4>' + (ds.length ? '<ul class="proc-rows">' + ds.map(function (d) { return '<li><div><strong>' + esc(d.reference) + '</strong><small>Received ' + esc(fmtDateTime(d.received_at)) + '</small></div>' + badge(d.status) + btn({ action: 'open-delivery', id: d.id, label: 'Open' }) + '</li>'; }).join('') + '</ul>' : '<p class="proc-muted">No deliveries recorded.</p>') + '</section>' +
                '<section class="proc-section"><h4>History</h4>' + timeline(o.history) + '</section>'
        };
    };

    /* ---- Delivery detail ---- */
    MODALS.delivery = function (p) {
        var d = byId(state.deliveries, p.id); if (!d) return null; var o = orderById(d.order_id);
        return {
            eyebrow: 'Delivery', title: (o ? o.reference : 'Order') + ' · ' + d.reference, sub: '<div class="proc-badges">' + badge(d.status) + '</div>',
            body: (d.status === 'inspection' && can('canInspectDelivery') ? '<div class="proc-detail-actions">' + btn({ action: 'inspect', id: d.id, label: 'Inspect delivery', icon: 'fa-clipboard-check', variant: 'primary' }) + '</div>' : '') +
                '<section class="proc-section"><dl class="proc-meta"><div><dt>Supplier</dt><dd>' + esc(supplierName(o && o.supplier_id)) + '</dd></div><div><dt>Received</dt><dd>' + esc(fmtDateTime(d.received_at)) + '</dd></div>' +
                (d.delivery_note_ref ? '<div><dt>Delivery note</dt><dd>' + esc(d.delivery_note_ref) + '</dd></div>' : '') + (d.condition ? '<div><dt>Condition</dt><dd>' + esc(d.condition) + '</dd></div>' : '') + (d.quality ? '<div><dt>Quality</dt><dd>' + esc(d.quality) + '</dd></div>' : '') + (d.notes ? '<div class="is-wide"><dt>Notes</dt><dd>' + esc(d.notes) + '</dd></div>' : '') + '</dl></section>' +
                '<section class="proc-section"><h4>Items</h4>' + table(['Item', 'Received', 'Damaged', 'Accepted', 'Rejected'], d.items.map(function (i) {
                    return '<tr><th scope="row" data-label="Item">' + esc(i.name) + '</th><td data-label="Received">' + esc(fmtQty(i.received)) + '</td><td data-label="Damaged">' + esc(fmtQty(i.damaged)) + '</td><td data-label="Accepted">' + (d.status === 'inspection' ? '—' : esc(fmtQty(i.accepted))) + '</td><td data-label="Rejected">' + (d.status === 'inspection' ? '—' : esc(fmtQty(i.rejected))) + '</td></tr>';
                }), 'is-stacked') + '</section><section class="proc-section"><h4>History</h4>' + timeline(d.history) + '</section>'
        };
    };

    /* ---- Reason / confirm dialog ---- */
    var REASONS = {
        'reject-request': { title: 'Reject request', msg: 'The request will be closed. Add a reason so the site team understands.', cta: 'Reject request', danger: true },
        'postpone': { title: 'Postpone request', msg: 'The request is kept but sourcing is paused. You can resume it later.', cta: 'Postpone' },
        'cancel-request': { title: 'Cancel request', msg: 'The request will be cancelled and no further action is possible.', cta: 'Cancel request', danger: true },
        'abandon': { title: 'Abandon request', msg: 'Use this when the need no longer exists after sourcing has started.', cta: 'Abandon request', danger: true },
        'cancel-order': { title: 'Cancel purchase order', msg: 'The order will be cancelled. Tell the supplier separately if it was already sent.', cta: 'Cancel order', danger: true },
        'close-order': { title: 'Close order with shortage', msg: 'The order will be marked completed even though quantities are still outstanding.', cta: 'Close order', danger: true }
    };
    MODALS.reason = function (p) {
        var c = REASONS[p.kind];
        return {
            eyebrow: 'Confirm', title: c.title,
            body: '<p>' + esc(c.msg) + '</p>' + field('Reason (optional)', '<textarea class="con-proc-textarea" rows="3" data-f="reason" autofocus></textarea>'),
            footer: btn({ action: 'modal-back', label: 'Keep as is' }) + btn({ action: 'confirm-reason', id: p.id, label: c.cta, variant: c.danger ? 'danger' : 'primary', extra: ' data-kind="' + p.kind + '"' })
        };
    };

    /* ---- Contact / supplier ---- */
    function waNumber(phone) { var d = String(phone || '').replace(/\D/g, ''); return d.charAt(0) === '0' ? '254' + d.slice(1) : d; }
    MODALS.contact = function (p) {
        var s = byId(state.suppliers, p.id); if (!s) return null;
        var link = function (href, icon, label, val) { return '<a class="con-btn con-btn-secondary" href="' + esc(href) + '"' + (href.indexOf('http') === 0 ? ' target="_blank" rel="noopener"' : '') + '>' + ic(icon) + ' ' + esc(label) + '<small>' + esc(val) + '</small></a>'; };
        return {
            eyebrow: 'Contact supplier', title: s.name,
            body: '<p class="proc-muted">These open your own phone, WhatsApp or email app. Nothing is sent from UOMS.</p><div class="proc-contact">' +
                (s.phone ? link('tel:' + s.phone.replace(/\s/g, ''), 'fa-phone', 'Call', s.phone) + link('sms:' + s.phone.replace(/\s/g, ''), 'fa-comment-sms', 'SMS', s.phone) + link('https://wa.me/' + waNumber(s.phone), 'fa-comment-dots', 'WhatsApp', s.phone) : '') +
                (s.email ? link('mailto:' + s.email, 'fa-envelope', 'Email', s.email) : '') + (!s.phone && !s.email ? '<p class="proc-muted">No contact details on file.</p>' : '') + '</div>'
        };
    };
    MODALS.supplier = function (p) {
        var s = byId(state.suppliers, p.id); if (!s) return null;
        var qs = state.quotations.filter(function (q) { return sameId(q.supplier_id, s.id); }), os = state.orders.filter(function (o) { return sameId(o.supplier_id, s.id); });
        var mats = supplierMaterialNames(s);
        return {
            eyebrow: 'Supplier', title: s.name,
            body: '<section class="proc-section"><dl class="proc-meta"><div><dt>Phone</dt><dd>' + esc(s.phone || '—') + '</dd></div><div><dt>Email</dt><dd>' + esc(s.email || '—') + '</dd></div><div><dt>Payment terms</dt><dd>' + esc(s.payment_terms || '—') + '</dd></div></dl></section>' +
                '<section class="proc-section"><h4>Materials supplied</h4>' + (mats.length ? '<ul class="proc-chips">' + mats.map(function (m) { return '<li class="proc-chip">' + esc(m) + '</li>'; }).join('') + '</ul>' : '<p class="proc-muted">None listed.</p>') + '</section>' +
                '<section class="proc-section"><h4>Procurement activity</h4>' + ((qs.length + os.length) ? '<ul class="proc-rows">' + qs.map(function (q) { var r = reqById(q.request_id); return '<li><div><strong>Quotation · ' + esc(r ? r.reference : '') + '</strong><small>' + esc(priceText(q.total)) + '</small></div>' + badge(q.status) + '</li>'; }).join('') +
                    os.map(function (o) { return '<li><div><strong>' + esc(o.reference) + '</strong><small>' + esc(priceText(orderTotal(o))) + '</small></div>' + badge(o.status) + btn({ action: 'open-order', id: o.id, label: 'Open' }) + '</li>'; }).join('') + '</ul>' : '<p class="proc-muted">No procurement activity on this site yet.</p>') + '</section>' +
                '<p class="proc-hint">Full supplier management lives in the UOMS Suppliers module.' + (SUPPLIER_ROUTE ? '' : ' (Connect SUPPLIER_ROUTE to link to it.)') + '</p>'
        };
    };
    MODALS.pickRequest = function (p) {
        var s = byId(state.suppliers, p.supplierId); if (!s) return null;
        var list = state.requests.filter(function (r) { return r.status === 'approved' && !orderOf(r.id) && !quotesOf(r.id).some(function (q) { return sameId(q.supplier_id, s.id) && q.status !== 'not_selected'; }); });
        return {
            eyebrow: 'Request quotation', title: 'Which request is ' + s.name + ' quoting for?',
            body: list.length ? '<ul class="proc-rows">' + list.map(function (r) { return '<li><div><strong>' + esc(r.reference) + ' · ' + esc(r.activity_name || 'Site request') + '</strong><small>' + esc(r.items.map(function (i) { return i.name; }).slice(0, 3).join(', ')) + '</small></div>' +
                btn({ action: 'quote-request', id: r.id, label: 'Select', variant: 'primary', extra: ' data-supplier="' + esc(s.id) + '"' }) + '</li>'; }).join('') + '</ul>'
                : empty('fa-clipboard-check', 'No approved requests need quotations', 'Approve a request first, then ask suppliers to quote.')
        };
    };

    /* ---- Quotation request (with auto-generated message) ---- */
    var channelPicker = function (sel) {
        return '<fieldset class="proc-channels"><legend>Send via</legend>' + CHANNELS.map(function (c) {
            return '<label class="proc-channel"><input type="radio" name="proc-channel" value="' + c[0] + '" data-f="channel"' + (c[0] === sel ? ' checked' : '') + '><span>' + ic(c[2].indexOf('whatsapp') > -1 ? 'fa-comment-dots' : c[2]) + ' ' + c[1] + '</span></label>';
        }).join('') + '</fieldset>';
    };
    var SIM_NOTE = '<div class="proc-alert" data-tone="info" role="note">' + ic('fa-flask') + '<span><strong>Sending is simulated.</strong> No SMS, WhatsApp message or email is actually transmitted until messaging is connected. The request is recorded as “prepared”.</span></div>';

    MODALS.quoteRequest = function (p) {
        var r = reqById(p.requestId); if (!r) return null;
        var asked = quotesOf(r.id).filter(function (q) { return q.status !== 'not_selected'; }).map(function (q) { return String(q.supplier_id); });
        var sups = state.suppliers.slice().map(function (s) { return { s: s, n: r.items.filter(function (i) { return supplierSupplies(s, i); }).length }; }).sort(function (a, b) { return b.n - a.n || a.s.name.localeCompare(b.s.name); });
        var pre = (p.preselect || []).map(String);
        return {
            eyebrow: 'Request quotation', title: r.reference + ' · ' + (r.activity_name || 'Site request'),
            body: '<form data-form="quote-request" data-request="' + esc(r.id) + '" novalidate><p class="proc-muted">Select one or more suppliers. Use Call to contact them, then either send a request or record a quotation you already received.</p>' +
                '<section class="proc-section"><h4>Materials</h4>' + qtyLines(r.items, 8) + '</section>' +
                '<section class="proc-section"><div class="proc-sel-head"><h4>Suppliers</h4>' + btn({ action: 'add-supplier', id: r.id, label: 'Add supplier', icon: 'fa-plus' }) + '</div>' + (sups.length ? '<label class="proc-field"><span class="proc-field-label">Sort suppliers</span><select class="proc-input" data-quote-sort><option value="relevance">Best material match</option><option value="name">Name A to Z</option><option value="preferred">Preferred first</option></select></label><ul class="proc-supplier-pick" data-supplier-sort-list>' + sups.map(function (x) {
                    var s = x.s, done = asked.indexOf(String(s.id)) > -1;
                    return '<li data-supplier-name="' + esc(s.name.toLowerCase()) + '" data-supplier-rank="' + x.n + '" data-supplier-preferred="' + (s.preferred ? '1' : '0') + '"><label><input type="checkbox" data-f="supplier" value="' + esc(s.id) + '" data-already-asked="' + (done ? 'true' : 'false') + '"' + (pre.indexOf(String(s.id)) > -1 ? ' checked' : '') + '><span><strong>' + esc(s.name) + '</strong>' + (s.preferred ? ' <span class="proc-badge" data-tone="success">' + ic('fa-star') + ' Preferred</span>' : '') +
                        '<small>' + esc([s.phone, s.email].filter(Boolean).join(' · ') || 'No contact details') + ' · ' + esc(s.payment_terms || 'Terms not set') + '</small>' +
                        '<small>' + (done ? 'Quotation already requested — record its reply below' : x.n === r.items.length ? 'Supplies all ' + x.n + ' requested items' : x.n ? 'Supplies ' + x.n + ' of ' + r.items.length + ' requested items' : 'Not listed for these items — confirm availability') + '</small></span></label>' +
                        (s.phone ? '<a class="proc-call-supplier" href="tel:' + esc(s.phone.replace(/[^+0-9]/g, '')) + '" aria-label="Call ' + esc(s.name) + '">' + ic('fa-phone') + ' Call</a>' : '') + '</li>';
                }).join('') + '</ul>' : empty('fa-store', 'No suppliers available', 'Add suppliers in the supplier-management module first.')) + '</section>' +
                '<section class="proc-section"><div class="proc-form-grid">' + field('Required delivery (optional)', '<input class="proc-input" type="date" data-f="required_by" min="' + todayISO() + '" value="' + esc(r.required_by ? String(r.required_by).slice(0, 10) : '') + '">') + '</div>' + channelPicker('email') +
                field('Message', '<textarea class="con-proc-textarea proc-message" rows="14" data-f="message" data-live="quote-message"></textarea>', 'Generated from the request. It is personalised for each selected supplier when sent; you can edit the wording.') + '</section>' + SIM_NOTE + '</form>',
            footer: btn({ action: 'modal-back', label: 'Cancel' }) + btn({ action: 'record-quote-direct', id: r.id, label: 'Record quote received', icon: 'fa-pen-to-square', variant: 'secondary', extra: ' data-role="record-quote-direct" disabled' }) + btn({ action: 'send-quotes', id: r.id, label: 'Send quotation request', icon: 'fa-paper-plane', variant: 'primary', extra: ' data-role="send-quotes"' }),
            after: function () { updateQuoteMessage(true); }
        };
    };
    function quoteForm() { return modal.querySelector('form[data-form="quote-request"]'); }
    function selectedQuoteSuppliers(form) {
        return Array.prototype.map.call(form.querySelectorAll('input[data-f="supplier"]:checked'), function (c) { return byId(state.suppliers, c.value); }).filter(Boolean);
    }
    function currentChannel(scope) { var c = scope.querySelector('input[data-f="channel"]:checked'); return c ? c.value : 'email'; }
    function updateQuoteMessage(force) {
        var form = quoteForm(); if (!form) return;
        var ta = form.querySelector('[data-f="message"]'), r = reqById(form.dataset.request), sel = selectedQuoteSuppliers(form);
        var sendBtn = modal.querySelector('[data-role="send-quotes"]');
        if (sendBtn) sendBtn.lastChild.textContent = ' Send quotation request' + (sel.length ? ' (' + sel.length + ')' : '');
        var recordBtn = modal.querySelector('[data-role="record-quote-direct"]');
        if (recordBtn) { recordBtn.disabled = sel.length !== 1; recordBtn.lastChild.textContent = ' Record quote received' + (sel.length === 1 ? ' from ' + sel[0].name : ' (select one supplier)'); }
        if (ta.dataset.edited === '1' && !force) return;
        var sup = sel[0] || { name: 'Supplier' };
        ta.value = buildQuotationMessage({ request: r, supplier: sup, channel: currentChannel(form), requiredBy: form.querySelector('[data-f="required_by"]').value });
        ta.dataset.edited = '0';
    }

    /* ---- Record quotation ---- */
    MODALS.quoteRecord = function (p) {
        var q = quoteById(p.quoteId); if (!q) return null; var r = reqById(q.request_id), s = byId(state.suppliers, q.supplier_id);
        return {
            eyebrow: 'Supplier reply', title: 'Record quotation · ' + supplierName(q.supplier_id),
            body: '<form data-form="quote-record" data-quote="' + esc(q.id) + '" novalidate><p class="proc-muted">Record the quote you received, including by phone or in person. Entering a total is enough; unit prices and delivery date are optional.</p>' +
                table(['Item', 'Quantity', 'Unit price (KES)'], r.items.map(function (i) {
                    return '<tr data-line-row="' + esc(i.item_id) + '"><th scope="row" data-label="Item">' + esc(i.name) + '</th><td data-label="Quantity">' + esc(qtyText(i.quantity, i.unit)) + '</td><td data-label="Unit price (KES)"><input class="proc-input" type="number" min="0" step="any" inputmode="decimal" data-k="unit_price" data-qty="' + i.quantity + '" aria-label="Unit price for ' + esc(i.name) + '" data-live="quote-total"></td></tr>';
                }), 'is-stacked') +
                '<div class="proc-form-grid">' + field('Total quotation (KES)', '<input class="proc-input" type="number" min="0" step="any" inputmode="decimal" data-f="total">', 'Filled from unit prices when you enter them; you can override it.') +
                field('Expected delivery date (optional)', '<input class="proc-input" type="date" data-f="delivery_date" min="' + todayISO() + '">') +
                field('Payment terms', '<input class="proc-input" type="text" data-f="payment_terms" value="' + esc(s ? s.payment_terms : '') + '" placeholder="e.g. 30 days, COD">') +
                field('Availability', '<select class="proc-input" data-f="availability"><option value="Full">All items available</option><option value="Partial">Partial availability</option><option value="Backorder">On back-order</option></select>') + '</div>' +
                field('Supplier note', '<textarea class="con-proc-textarea" rows="2" data-f="note" placeholder="Anything the supplier mentioned…"></textarea>') + '</form>',
            footer: btn({ action: 'modal-back', label: 'Cancel' }) + btn({ action: 'save-quote', id: q.id, label: 'Save quotation', icon: 'fa-check', variant: 'primary' })
        };
    };

    /* ---- Compare ---- */
    MODALS.compare = function (p) {
        var r = reqById(p.requestId); if (!r) return null;
        var qs = quotesOf(r.id).filter(function (q) { return q.status === 'received' || q.status === 'selected'; });
        var pending = quotesOf(r.id).filter(function (q) { return q.status === 'requested'; });
        var order = orderOf(r.id), sel = qs.find(function (q) { return q.status === 'selected'; });
        if (!qs.length) return { eyebrow: 'Compare', title: r.reference, body: empty('fa-inbox', 'No quotations received yet', 'Record supplier replies to compare them here.') };
        var totals = qs.filter(function (q) { return q.total > 0; }), min = totals.length ? Math.min.apply(null, totals.map(function (q) { return q.total; })) : null;
        var dates = qs.filter(function (q) { return dateOf(q.delivery_date); }).map(function (q) { return dateOf(q.delivery_date).getTime(); }), fast = dates.length ? Math.min.apply(null, dates) : null;
        var tag = function (q) {
            var t = [];
            if (min != null && q.total === min && qs.length > 1) t.push('<span class="proc-badge" data-tone="success">' + ic('fa-tag') + ' Lowest price</span>');
            if (fast != null && dateOf(q.delivery_date) && dateOf(q.delivery_date).getTime() === fast && qs.length > 1) t.push('<span class="proc-badge" data-tone="info">' + ic('fa-bolt') + ' Fastest</span>');
            var s = byId(state.suppliers, q.supplier_id); if (s && s.preferred) t.push('<span class="proc-badge" data-tone="success">' + ic('fa-star') + ' Preferred</span>');
            return t.join(' ');
        };
        var rows = r.items.map(function (i) {
            return '<tr><th scope="row">' + esc(i.name) + '<small>' + esc(qtyText(i.quantity, i.unit)) + '</small></th>' + qs.map(function (q) {
                var up = q.line_prices[String(i.item_id)], lt = quoteLineTotal(q, i);
                return '<td>' + (up == null ? '—' : esc(priceText(lt)) + '<small>@ ' + esc(priceText(up)) + '</small>') + '</td>';
            }).join('') + '</tr>';
        });
        rows.push('<tr class="is-total"><th scope="row">Total</th>' + qs.map(function (q) { return '<td' + (min != null && q.total === min && qs.length > 1 ? ' class="is-best"' : '') + '><strong>' + esc(priceText(q.total)) + '</strong></td>'; }).join('') + '</tr>');
        rows.push('<tr><th scope="row">Delivery</th>' + qs.map(function (q) { return '<td>' + esc(fmtDate(q.delivery_date)) + '</td>'; }).join('') + '</tr>');
        rows.push('<tr><th scope="row">Payment terms</th>' + qs.map(function (q) { return '<td>' + esc(q.payment_terms || '—') + '</td>'; }).join('') + '</tr>');
        rows.push('<tr><th scope="row">Availability</th>' + qs.map(function (q) { return '<td>' + esc(q.availability || '—') + '</td>'; }).join('') + '</tr>');
        rows.push('<tr><th scope="row">Supplier note</th>' + qs.map(function (q) { return '<td>' + esc(q.note || '—') + '</td>'; }).join('') + '</tr>');
        rows.push('<tr><th scope="row">Select</th>' + qs.map(function (q) {
            return '<td>' + (q.status === 'selected' ? badge('selected') : (!order && can('canCreatePurchaseOrder') ? btn({ action: 'select-quote', id: q.id, label: sel ? 'Switch to this supplier' : 'Select supplier', variant: sel ? 'secondary' : 'primary' }) : '—')) + '</td>';
        }).join('') + '</tr>');
        return {
            eyebrow: 'Compare quotations', title: r.reference + ' · ' + (r.activity_name || 'Site request'),
            body: '<p class="proc-muted">Nothing is chosen automatically — the cheapest option is only highlighted. You decide.</p>' +
                '<div class="proc-table-wrap"><table class="proc-table proc-compare"><thead><tr><th scope="col">Item</th>' + qs.map(function (q) { return '<th scope="col">' + esc(supplierName(q.supplier_id)) + '<div class="proc-badges">' + tag(q) + '</div></th>'; }).join('') + '</tr></thead><tbody>' + rows.join('') + '</tbody></table></div>' +
                (pending.length ? '<p class="proc-muted">Still waiting for: ' + esc(pending.map(function (q) { return supplierName(q.supplier_id); }).join(', ')) + '.</p>' : ''),
            footer: btn({ action: 'modal-back', label: 'Close' }) + (!order && r.status === 'approved' && sel && can('canCreatePurchaseOrder') ? btn({ action: 'create-po', id: r.id, label: 'Create purchase order', icon: 'fa-file-invoice', variant: 'primary' }) : '')
        };
    };

    /* ---- Purchase order ---- */
    MODALS.po = function (p) {
        var r = reqById(p.requestId); if (!r) return null;
        var q = p.quotationId ? quoteById(p.quotationId) : quotesOf(r.id).find(function (x) { return x.status === 'selected'; });
        var direct = !!p.direct, suppliers = state.suppliers.slice().map(function (s) {
            return { supplier: s, matches: r.items.filter(function (i) { return supplierSupplies(s, i); }).length };
        }).sort(function (a, b) { return b.matches - a.matches || a.supplier.name.localeCompare(b.supplier.name); });
        if (!q && !direct) return { eyebrow: 'Purchase order', title: r.reference, body: empty('fa-scale-balanced', 'Select a supplier first', 'Choose a quotation or create an order directly from the approved request.') };
        var supplierId = direct ? (p.supplierId || null) : q.supplier_id;
        var s = byId(state.suppliers, supplierId);
        return {
            eyebrow: direct ? 'Direct purchase order' : 'Purchase order', title: (direct ? 'Order without quotation · ' : 'New order · ') + (direct ? r.reference : supplierName(q.supplier_id)),
            body: '<form data-form="po" data-request="' + esc(r.id) + '" data-quote="' + esc(q ? q.id : '') + '" data-direct="' + (direct ? 'true' : 'false') + '" novalidate>' +
                (direct ? '<div class="proc-alert" data-tone="warn" role="note">' + ic('fa-triangle-exclamation') + '<span><strong>Direct order — quotation sourcing is skipped.</strong> Use this when you already know the supplier, price and availability. Enter the agreed total or item prices and confirm the terms before sending.</span></div>' : '<p class="proc-muted">Inherited from ' + esc(r.reference) + ' and the selected quotation. Adjust only if the agreement differs.</p>') +
                (direct ? '<input type="hidden" data-f="supplier_id" value="' + esc(supplierId || '') + '">' + '<div class="proc-sel-head"><span><strong>' + esc(s ? s.name : 'No supplier selected') + '</strong><small>Availability and pricing are confirmed directly in this order.</small></span>' + btn({ action: 'pick-po-supplier', id: r.id, label: 'Choose supplier', icon: 'fa-building' }) + '</div>' : '') +
                table(['Item', 'Quantity', 'Unit price (KES)', 'Line total'], r.items.map(function (i) {
                    var up = q && q.line_prices[String(i.item_id)];
                    return '<tr data-line-row="' + esc(i.item_id) + '"><th scope="row" data-label="Item">' + esc(i.name) + '<small>' + esc(i.unit) + '</small></th><td data-label="Quantity"><input class="proc-input" type="number" min="0" step="any" inputmode="decimal" data-k="quantity" value="' + i.quantity + '" data-live="po-total" aria-label="Quantity of ' + esc(i.name) + '"></td>' +
                        '<td data-label="Unit price (KES)"><input class="proc-input" type="number" min="0" step="any" inputmode="decimal" data-k="unit_price" value="' + (up == null ? '' : up) + '" placeholder="—" data-live="po-total" aria-label="Unit price of ' + esc(i.name) + '"></td><td data-label="Line total" data-role="line-total">—</td></tr>';
                }), 'is-stacked') +
                '<p class="proc-po-total">Order total <strong data-role="po-total" data-quote-total="' + (q && q.total != null ? q.total : '') + '">—</strong></p>' +
                (direct ? field('Total quotation (KES)', '<input class="proc-input" type="number" min="0" step="any" inputmode="decimal" data-f="direct_total" data-live="po-total">', 'Enter the total already agreed with the supplier. Per-item prices are optional on a direct order.') : '') +
                '<div class="proc-form-grid">' + field('Expected delivery date', '<input class="proc-input" type="date" data-f="expected_date" value="' + esc(String((q && q.delivery_date) || r.required_by || '').slice(0, 10)) + '">') +
                field('Payment terms', '<input class="proc-input" type="text" data-f="payment_terms" value="' + esc((q && q.payment_terms) || (s && s.payment_terms) || '') + '">') + '</div>' +
                (direct ? '<label class="proc-direct-confirm"><input type="checkbox" data-f="direct_confirm" value="yes"><span>I confirmed supplier availability and agreed terms. This order will be recorded without a quotation.</span></label>' : '') +
                field('Order note (optional)', '<textarea class="con-proc-textarea" rows="2" data-f="note"></textarea>') + '</form>',
            footer: btn({ action: 'modal-back', label: 'Cancel' }) + btn({ action: 'save-po', id: r.id, label: direct ? 'Save direct-order draft' : 'Save as draft', extra: ' data-mode="draft"' }) + btn({ action: 'save-po', id: r.id, label: direct ? 'Create and send direct order' : 'Create and send', icon: 'fa-paper-plane', variant: 'primary', extra: ' data-mode="sent"' }),
            after: function () { updatePOTotal(); }
        };
    };
    function updatePOTotal() {
        var f = modal.querySelector('form[data-form="po"]'); if (!f) return;
        var directTotal = f.querySelector('[data-f="direct_total"]');
        if (directTotal && directTotal.value !== '') {
            f.querySelector('[data-role="po-total"]').textContent = priceText(num(directTotal.value));
            return;
        }
        var total = 0, all = true;
        f.querySelectorAll('[data-line-row]').forEach(function (row) {
            var q = row.querySelector('[data-k="quantity"]').value, u = row.querySelector('[data-k="unit_price"]').value, cell = row.querySelector('[data-role="line-total"]');
            if (u === '') { all = false; cell.textContent = '—'; } else { var t = num(q) * num(u); total += t; cell.textContent = priceText(t); }
        });
        var out = f.querySelector('[data-role="po-total"]'), qt = out.dataset.quoteTotal;
        out.textContent = all ? priceText(total) : (qt !== '' ? priceText(num(qt)) + ' (quotation total)' : '—');
    }
    function updateQuoteTotal() {
        var f = modal.querySelector('form[data-form="quote-record"]'); if (!f) return;
        var t = 0, any = false;
        f.querySelectorAll('[data-k="unit_price"]').forEach(function (i) { if (i.value !== '') { any = true; t += num(i.value) * num(i.dataset.qty); } });
        if (any) f.querySelector('[data-f="total"]').value = Math.round(t * 100) / 100;
    }

    /* ---- Commitment ---- */
    MODALS.commit = function (p) {
        var o = orderById(p.orderId); if (!o) return null;
        return {
            eyebrow: 'Supplier commitment', title: o.reference + ' · ' + supplierName(o.supplier_id),
            body: '<form data-form="commit" data-order="' + esc(o.id) + '" novalidate><p>Record that the supplier has confirmed they will fulfil this order.</p><div class="proc-form-grid">' +
                field('Committed delivery date', '<input class="proc-input" type="date" data-f="committed_delivery_date" value="' + esc(String(o.expected_date || '').slice(0, 10)) + '">') +
                field('Confirmed with / reference', '<input class="proc-input" type="text" data-f="commitment_note" placeholder="e.g. Called John, confirmed by phone">') + '</div></form>',
            footer: btn({ action: 'modal-back', label: 'Cancel' }) + btn({ action: 'save-commit', id: o.id, label: 'Mark committed', icon: 'fa-handshake', variant: 'primary' })
        };
    };

    /* ---- Balance request ---- */
    MODALS.balance = function (p) {
        var o = orderById(p.orderId); if (!o) return null; var s = byId(state.suppliers, o.supplier_id) || { name: 'Supplier' };
        if (!outstandingLines(o).length) return { eyebrow: 'Request balance', title: o.reference, body: empty('fa-circle-check', 'Nothing outstanding', 'All ordered quantities have been delivered or are awaiting inspection.') };
        return {
            eyebrow: 'Request balance', title: o.reference + ' · ' + s.name,
            body: '<form data-form="balance" data-order="' + esc(o.id) + '" novalidate>' + channelPicker('email') + field('Message', '<textarea class="con-proc-textarea proc-message" rows="10" data-f="message">' + esc(buildBalanceMessage(o, s)) + '</textarea>') + SIM_NOTE + '</form>',
            footer: btn({ action: 'modal-back', label: 'Cancel' }) + btn({ action: 'send-balance', id: o.id, label: 'Send balance request', icon: 'fa-paper-plane', variant: 'primary' })
        };
    };

    /* ---- Receive delivery ---- */
    MODALS.receive = function (p) {
        var o = orderById(p.orderId); if (!o) return null; var lines = lineSummary(o);
        return {
            eyebrow: 'Record delivery', title: o.reference + ' · ' + supplierName(o.supplier_id),
            body: '<form data-form="receive" data-order="' + esc(o.id) + '" novalidate><p class="proc-muted">Quantities are pre-filled with what is still outstanding. Change them to what actually arrived.</p>' +
                '<div class="proc-recv">' + lines.map(function (l) {
                    return '<div class="proc-recv-row" data-line-row="' + esc(l.item_id) + '" data-outstanding="' + l.outstanding + '"><div class="proc-recv-name"><strong>' + esc(l.name) + '</strong><small>Ordered ' + esc(qtyText(l.ordered, l.unit)) + ' · accepted ' + esc(fmtQty(l.accepted)) + ' · outstanding ' + esc(fmtQty(l.outstanding)) + '</small></div>' +
                        field('Received', '<input class="proc-input" type="number" min="0" step="any" inputmode="decimal" data-k="received" data-live="receive" value="' + l.outstanding + '">') +
                        field('Damaged', '<input class="proc-input" type="number" min="0" step="any" inputmode="decimal" data-k="damaged" data-live="receive" value="0">') +
                        '<div class="proc-recv-flag" data-role="flag" aria-live="polite"></div>' +
                        '<div class="proc-recv-over" data-role="over" hidden>' + field('Over-delivery — how to handle?', '<select class="proc-input" data-k="over_delivery_action"><option value="hold">Hold — decide at inspection</option><option value="accept_excess">Accept the excess</option><option value="return">Return the excess</option></select>') + '</div></div>';
                }).join('') + '</div><div class="proc-form-grid">' + field('Delivery note no. (optional)', '<input class="proc-input" type="text" data-f="delivery_note_ref">') + field('Received on', '<input class="proc-input" type="date" data-f="received_at" value="' + todayISO() + '" max="' + todayISO() + '">') + '</div>' +
                field('Notes (optional)', '<textarea class="con-proc-textarea" rows="2" data-f="notes"></textarea>') + '</form>',
            footer: btn({ action: 'modal-back', label: 'Cancel' }) + btn({ action: 'save-receive', id: o.id, label: 'Record delivery', icon: 'fa-truck-ramp-box', variant: 'primary' }),
            after: function () { updateReceiveFlags(); }
        };
    };
    function updateReceiveFlags() {
        modal.querySelectorAll('.proc-recv-row').forEach(function (row) {
            var rec = num(row.querySelector('[data-k="received"]').value), dam = num(row.querySelector('[data-k="damaged"]').value), out = num(row.dataset.outstanding);
            var flags = [];
            if (rec > 0 && rec < out) flags.push(['warn', 'Short delivery: ' + fmtQty(out - rec) + ' will remain outstanding']);
            if (rec > out) flags.push(['warn', 'Over-delivery: ' + fmtQty(rec - out) + ' more than outstanding']);
            if (dam > 0) flags.push(['danger', fmtQty(dam) + ' damaged' + (dam > rec ? ' — more than received' : '')]);
            row.querySelector('[data-role="flag"]').innerHTML = flags.map(function (f) { return '<span class="proc-badge" data-tone="' + f[0] + '">' + ic('fa-triangle-exclamation') + ' ' + esc(f[1]) + '</span>'; }).join(' ');
            row.querySelector('[data-role="over"]').hidden = !(rec > out);
        });
    }

    /* ---- Inspect delivery ---- */
    function inspectDefaults(d, item, outstandingBefore, overAction, damagedAction) {
        var accDam = damagedAction === 'accept_anyway';
        var rejected = accDam ? 0 : item.damaged, good = item.received - rejected, accepted = good;
        if (item.received > outstandingBefore && overAction !== 'accept_excess') {
            accepted = Math.min(good, outstandingBefore);
            rejected = overAction === 'return' ? item.received - accepted : rejected;
        }
        return { accepted: Math.max(0, accepted), rejected: Math.max(0, rejected) };
    }
    MODALS.inspect = function (p) {
        var d = byId(state.deliveries, p.deliveryId); if (!d || d.status !== 'inspection') return d ? MODALS.delivery({ id: d.id }) : null;
        var o = orderById(d.order_id), before = lineSummary(o, d.id), anyDamaged = d.items.some(function (i) { return i.damaged > 0; });
        return {
            eyebrow: 'Quality inspection', title: o.reference + ' · ' + d.reference,
            body: '<form data-form="inspect" data-delivery="' + esc(d.id) + '" novalidate><div class="proc-recv">' + d.items.map(function (i) {
                var b = before.find(function (x) { return sameId(x.item_id, i.item_id); }) || { outstanding: i.received, ordered: i.received };
                var over = i.received > b.outstanding, dflt = inspectDefaults(d, i, b.outstanding, i.over_delivery_action || 'hold', 'reject');
                return '<div class="proc-recv-row" data-line-row="' + esc(i.item_id) + '" data-received="' + i.received + '" data-outstanding="' + b.outstanding + '" data-damaged="' + i.damaged + '"><div class="proc-recv-name"><strong>' + esc(i.name) + '</strong><small>Ordered ' + esc(qtyText(b.ordered, i.unit)) + ' · received ' + esc(fmtQty(i.received)) + (i.damaged ? ' · ' + esc(fmtQty(i.damaged)) + ' damaged' : '') + (over ? ' · over by ' + esc(fmtQty(i.received - b.outstanding)) : '') + '</small></div>' +
                    field('Accepted', '<input class="proc-input" type="number" min="0" step="any" inputmode="decimal" data-k="accepted" data-live="inspect" value="' + dflt.accepted + '">') +
                    field('Rejected', '<input class="proc-input" type="number" min="0" step="any" inputmode="decimal" data-k="rejected" data-live="inspect" value="' + dflt.rejected + '">') +
                    (i.damaged ? field('Damaged goods', '<select class="proc-input" data-k="damaged_action" data-live="inspect-reset"><option value="reject">Reject damaged quantity</option><option value="replace">Reject and request replacement</option><option value="accept_anyway">Accept anyway</option></select>') : '') +
                    (over ? field('Over-delivery', '<select class="proc-input" data-k="over_delivery_action" data-live="inspect-reset"><option value="hold"' + (i.over_delivery_action === 'hold' || !i.over_delivery_action ? ' selected' : '') + '>Hold excess</option><option value="accept_excess"' + (i.over_delivery_action === 'accept_excess' ? ' selected' : '') + '>Accept excess</option><option value="return"' + (i.over_delivery_action === 'return' ? ' selected' : '') + '>Return excess</option></select>') : '') +
                    '<div class="proc-recv-flag" data-role="flag" aria-live="polite"></div></div>';
            }).join('') + '</div><div class="proc-form-grid">' +
                field('Condition', '<select class="proc-input" data-f="condition"><option' + (anyDamaged ? '' : ' selected') + '>Good</option><option' + (anyDamaged ? ' selected' : '') + '>Minor damage</option><option>Damaged</option></select>') +
                field('Quality', '<select class="proc-input" data-f="quality"><option>Meets specification</option><option>Minor issues</option><option>Does not meet specification</option></select>') + '</div>' +
                field('Notes (optional)', '<textarea class="con-proc-textarea" rows="2" data-f="notes"></textarea>') + '</form>',
            footer: btn({ action: 'modal-back', label: 'Inspect later' }) +
                (can('canRejectDelivery') ? btn({ action: 'save-inspect', id: d.id, label: 'Reject', icon: 'fa-xmark', extra: ' data-decision="reject"' }) : '') +
                btn({ action: 'save-inspect', id: d.id, label: 'Partially accept', icon: 'fa-circle-half-stroke', extra: ' data-decision="partial"' }) +
                btn({ action: 'save-inspect', id: d.id, label: 'Accept', icon: 'fa-check', variant: 'primary', extra: ' data-decision="accept"' }),
            after: function () { updateInspectState(); }
        };
    };
    function updateInspectState() {
        var f = modal.querySelector('form[data-form="inspect"]'); if (!f) return;
        var rec = 0, acc = 0, rej = 0, bad = false;
        f.querySelectorAll('.proc-recv-row').forEach(function (row) {
            var r = num(row.dataset.received), a = num(row.querySelector('[data-k="accepted"]').value), j = num(row.querySelector('[data-k="rejected"]').value);
            rec += r; acc += a; rej += j;
            var msgs = [], over = a + j > r + 1e-9;
            if (over) { bad = true; msgs.push(['danger', 'Accepted + rejected is more than received']); }
            var outB = num(row.dataset.outstanding); if (a > outB + 1e-9) msgs.push(['warn', 'Accepting ' + fmtQty(a - outB) + ' above the ordered quantity']);
            if (r - a - j > 1e-9) msgs.push(['info', fmtQty(r - a - j) + ' not yet decided']);
            row.querySelector('[data-role="flag"]').innerHTML = msgs.map(function (m) { return '<span class="proc-badge" data-tone="' + m[0] + '">' + ic('fa-circle-info') + ' ' + esc(m[1]) + '</span>'; }).join(' ');
        });
        var set = function (dec, ok, why) { var b = modal.querySelector('[data-decision="' + dec + '"]'); if (b) { b.disabled = !ok || bad; b.title = (!ok || bad) ? why : ''; } };
        set('accept', acc > 0 && Math.abs(acc - rec) < 1e-9, 'Accept requires every received unit to be accepted');
        set('partial', acc > 0 && acc < rec, 'Partial acceptance needs some accepted and some not accepted');
        set('reject', acc === 0, 'Set accepted quantities to 0 to reject');
    }

    /* ---- Edit request ---- */
    MODALS.editRequest = function (p) {
        var r = reqById(p.requestId); if (!r) return null; var items = p.items;
        var used = items.map(function (i) { return String(i.item_id); });
        return {
            eyebrow: 'Edit request', title: r.reference,
            body: '<form data-form="edit-request" data-request="' + esc(r.id) + '" novalidate><p class="proc-muted">Changes are recorded in the request history.</p>' +
                (items.length ? table(['Item', 'Quantity', 'Unit', 'Remove'], items.map(function (i) {
                    return '<tr data-line-row="' + esc(i.item_id) + '"><th scope="row" data-label="Item">' + esc(i.name) + '</th><td data-label="Quantity"><input class="proc-input" type="number" min="0" step="any" inputmode="decimal" data-k="quantity" value="' + i.quantity + '" aria-label="Quantity of ' + esc(i.name) + '"></td><td data-label="Unit">' + esc(i.unit) + '</td><td><button type="button" class="con-btn con-btn-secondary" data-proc-action="edit-remove-item" data-id="' + esc(i.item_id) + '" aria-label="Remove ' + esc(i.name) + '">' + ic('fa-trash') + '</button></td></tr>';
                }), 'is-stacked') : '<p class="proc-muted">No items. Add a material below.</p>') +
                '<div class="proc-add-row">' + field('Add material', '<select class="proc-input" data-role="edit-add"><option value="">Choose…</option>' + state.materials.filter(function (m) { return used.indexOf(String(m.id)) < 0; }).map(function (m) { return '<option value="' + esc(m.id) + '">' + esc(m.name) + ' (' + esc(m.unit) + ')</option>'; }).join('') + '</select>') +
                btn({ action: 'edit-add-item', label: 'Add', icon: 'fa-plus' }) + '</div>' +
                field('Note', '<textarea class="con-proc-textarea" rows="2" data-f="note">' + esc(r.note) + '</textarea>') + '</form>',
            footer: btn({ action: 'modal-back', label: 'Cancel' }) + btn({ action: 'save-edit', id: r.id, label: 'Save changes', icon: 'fa-check', variant: 'primary' })
        };
    };

    /* ======================================================================
     * 19. Request drawer (existing markup)
     * ==================================================================== */
    function openDrawer() {
        if (!can('canCreateRequest')) { setFlash('error', 'You do not have permission to create material requests.'); return; }
        lastFocus = document.activeElement;
        state.draft = { items: [], activity_id: '', phase: '', note: '', search: '', submitting: false };
        drawer.classList.add('is-open'); drawer.setAttribute('aria-hidden', 'false'); backdrop.hidden = false; syncProcurementModalBounds();
        document.getElementById('materialSearch').value = ''; document.getElementById('requestNote').value = '';
        renderDrawer();
        var err = ensureDrawerError(); err.hidden = true;
        setTimeout(function () { var s = document.getElementById('materialSearch'); if (s) s.focus({ preventScroll: true }); }, 30);
    }
    function closeDrawer() {
        if (drawer.getAttribute('aria-hidden') === 'true') return;
        drawer.classList.remove('is-open'); drawer.setAttribute('aria-hidden', 'true'); state.draft = null;
        if (modal.hidden) backdrop.hidden = true;
        syncProcurementModalBounds();
        if (lastFocus && lastFocus.isConnected) lastFocus.focus({ preventScroll: true });
    }
    function ensureDrawerError() {
        var e = document.getElementById('procDrawerError');
        if (!e) { e = document.createElement('div'); e.id = 'procDrawerError'; e.className = 'proc-inline-error'; e.setAttribute('role', 'alert'); e.hidden = true; drawer.querySelector('.con-proc-drawer-body').prepend(e); }
        return e;
    }
    function draftActivity() { return byIdIn(state.overview.activities || [], state.draft.activity_id); }
    function renderDrawer() {
        if (!state.draft) return;
        var d = state.draft, ov = state.overview;
        var phases = uniq((ov.activities || []).map(function (a) { return a.phase; }).filter(Boolean));
        var phaseSelect = document.getElementById('requestPhase'), activitySelect = document.getElementById('requestActivity');
        phaseSelect.innerHTML = '<option value="">All phases</option>' + phases.map(function (phase) {
            return '<option value="' + esc(phase) + '">' + esc(phase) + '</option>';
        }).join('');
        phaseSelect.value = d.phase || '';
        var activities = (ov.activities || []).filter(function (a) { return !d.phase || lc(a.phase) === lc(d.phase); });
        activitySelect.innerHTML = '<option value="">General site request</option>' + activities.map(function (a) {
            return '<option value="' + esc(a.id) + '">' + esc(a.name) + (a.status ? ' · ' + esc(a.status.replace(/_/g, ' ')) : '') + '</option>';
        }).join('');
        activitySelect.value = activities.some(function (a) { return sameId(a.id, d.activity_id); }) ? String(d.activity_id) : '';
        if (activitySelect.value === '' && d.activity_id !== '') {
            d.activity_id = '';
            act = null;
        }
        renderDrawerSuggestions(); renderDrawerSelected();
        updateSubmitState();
    }
    function renderDrawerSuggestions() {
        var d = state.draft, el = document.getElementById('materialSuggestions');
        var has = function (id) { return d.items.some(function (i) { return sameId(i.item_id, id); }); };
        if (d.search.trim()) {
            var q = lc(d.search.trim());
            var hits = state.materials.filter(function (m) { return lc(m.name).indexOf(q) > -1 || lc(m.category).indexOf(q) > -1; }).slice(0, 8);
            el.innerHTML = hits.length ? '<ul class="proc-sugg-list">' + hits.map(function (m) {
                var stock = stockFor(m);
                return '<li><span><strong>' + esc(m.name) + '</strong><small>' + esc(m.category) + ' · ' + esc(m.unit) + (stock ? ' · ' + (stock.available <= stock.reorderLevel ? 'Low stock: ' : 'Available: ') + esc(fmtQty(stock.available)) + ' ' + esc(m.unit) : '') + '</small></span>' + (has(m.id) ? '<span class="proc-muted">Added</span>' : '<button type="button" class="con-btn con-btn-secondary" data-proc-action="add-draft-material" data-id="' + esc(m.id) + '">' + ic('fa-plus') + ' Add</button>') + '</li>';
            }).join('') + '</ul>' : '<p class="proc-muted">No materials match “' + esc(d.search) + '”.</p>';
            return;
        }
        var suggestions = quantitySuggestions(6);
        el.innerHTML = suggestions.length
            ? '<div class="proc-sugg-head"><strong>Quantity-based suggestions</strong></div>' +
                '<p class="proc-hint">Ranked by recorded stock on hand against reorder levels. Add items individually and confirm the request quantity.</p>' +
                '<ul class="proc-sugg-list">' + suggestions.map(function (item) {
                    var m = item.material, stock = item.stock;
                    return '<li><span><strong>' + esc(m.name) + '</strong><small>' + esc(fmtQty(stock.available)) + ' ' + esc(m.unit) + ' available · reorder level ' +
                        esc(fmtQty(stock.reorderLevel)) + (item.deficit > 0 ? ' · ' + esc(fmtQty(item.deficit)) + ' below reorder level' : ' · at reorder level') + '</small></span>' +
                        (has(m.id) ? '<span class="proc-muted">Added</span>' : '<button type="button" class="con-btn con-btn-secondary" data-proc-action="add-draft-material" data-id="' +
                            esc(m.id) + '" data-qty="' + Math.max(1, item.deficit) + '">' + ic('fa-plus') + ' Add</button>') + '</li>';
                }).join('') + '</ul><p class="proc-hint">Stock levels and reorder points are maintained in Construction Resources.</p>'
            : '<p class="proc-muted">No materials are at or below their recorded reorder level. Search the catalog to choose materials manually.</p>';
    }
    function renderDrawerSelected() {
        var d = state.draft, el = document.getElementById('selectedMaterials');
        el.innerHTML = '<div class="proc-sel-head"><strong>Selected materials (' + d.items.length + ')</strong></div>' + (d.items.length ? '<ul class="proc-sel-list">' + d.items.map(function (i) {
            return '<li><span class="proc-sel-name">' + esc(i.name) + '</span><input class="proc-input" type="number" min="0" step="any" inputmode="decimal" value="' + i.quantity + '" data-draft-qty="' + esc(i.item_id) + '" aria-label="Quantity of ' + esc(i.name) + '">' +
                '<input class="proc-input proc-unit" type="text" value="' + esc(i.unit) + '" data-draft-unit="' + esc(i.item_id) + '" aria-label="Unit for ' + esc(i.name) + '" maxlength="12">' +
                '<button type="button" class="con-icon-btn" data-proc-action="remove-draft-material" data-id="' + esc(i.item_id) + '" aria-label="Remove ' + esc(i.name) + '">' + ic('fa-trash') + '</button></li>';
        }).join('') + '</ul>' : '<p class="proc-muted">Nothing selected yet. Add a suggested material or search the catalog.</p>');
    }
    function updateSubmitState() {
        var b = document.getElementById('submitRequestBtn'); if (!b || !state.draft) return;
        b.disabled = state.draft.submitting || !state.draft.items.length;
    }
    function addDraftItem(id, qty) {
        var d = state.draft; if (d.items.some(function (i) { return sameId(i.item_id, id); })) return;
        var m = byId(state.materials, id); if (!m) return;
        d.items.push({ item_id: m.id, name: m.name, unit: m.unit, quantity: qty > 0 ? qty : (m.default_quantity || 1) });
    }
    async function submitDraft() {
        var d = state.draft; if (!d || d.submitting) return;
        var err = ensureDrawerError(); err.hidden = true;
        var bad = d.items.find(function (i) { return !(num(i.quantity) > 0); });
        if (!d.items.length) { err.textContent = 'Add at least one material.'; err.hidden = false; return; }
        if (bad) { err.textContent = 'Enter a quantity greater than zero for ' + bad.name + '.'; err.hidden = false; return; }
        d.submitting = true; updateSubmitState();
        var b = document.getElementById('submitRequestBtn'); setBtnBusy(b, true);
        try {
            var payload = {
                items: d.items.map(function (i) { return { item_type: 'material', item_id: i.item_id, quantity: num(i.quantity), unit: i.unit }; }),
                activity_id: d.activity_id === '' ? null : d.activity_id, note: document.getElementById('requestNote').value.trim()
            };
            var res = await http('POST', API.requests(state.siteId), payload);
            var created = objOf(res, 'request');
            closeDrawer();
            await refresh(['requests']);
            state.filters.requests = 'active'; state.highlightId = created && created.id != null ? created.id : null;
            setFlash('success', 'Material request submitted' + (created && created.reference ? ' (' + created.reference + ')' : '') + '. It is now waiting for approval.');
            setView('requests'); renderChrome();
        } catch (e) {
            err.textContent = e.message || 'The request could not be submitted.'; err.hidden = false;
            if (state.draft) { state.draft.submitting = false; updateSubmitState(); }
        } finally { setBtnBusy(b, false); if (state.draft) updateSubmitState(); }
    }

    /* ======================================================================
     * 20. Mutations (workflow actions)
     * ==================================================================== */
    function readFields(scope) {
        var o = {};
        scope.querySelectorAll('[data-f]').forEach(function (el) {
            var k = el.dataset.f;
            if (el.type === 'checkbox') { if (!o[k]) o[k] = []; if (el.checked) o[k].push(el.value); }
            else if (el.type === 'radio') { if (el.checked) o[k] = el.value; }
            else o[k] = el.value;
        });
        return o;
    }
    function readLines(scope) {
        return Array.prototype.map.call(scope.querySelectorAll('[data-line-row]'), function (row) {
            var o = { item_id: row.dataset.lineRow };
            row.querySelectorAll('[data-k]').forEach(function (i) { o[i.dataset.k] = (i.type === 'number') ? (i.value === '' ? null : num(i.value)) : i.value; });
            return o;
        });
    }
    var origId = function (items, id) { var x = items.find(function (i) { return sameId(i.item_id, id); }); return x ? x.item_id : id; };

    async function afterMutation(names, successText, next) {
        await refresh(names);
        if (successText) setFlash('success', successText);
        if (next) next(); else { renderChrome(); renderView(); if (state.modal) renderModal(); }
    }

    var ACTIONS = {
        'refresh': function (el) { return run(el, 'refresh', function () { state.error = null; return loadAll(true); }); },
        'new-request': function () { openDrawer(); },
        'dismiss-flash': function () { state.flash = null; renderAttention(); },
        'goto': function (el) { if (el.dataset.filter) state.filters.requests = el.dataset.filter; if (el.dataset.id === 'orders' && el.dataset.filter) state.filters.orders = el.dataset.filter; closeModal(); setView(el.dataset.id); },
        'filter': function (el) { state.filters[el.dataset.scope] = el.dataset.filter; renderView(); var f = document.querySelector('.proc-filter.is-active'); if (f) f.focus(); },
        'modal-back': function () { goBack(); },

        'open-request': function (el) { openModal('request', { id: el.dataset.id }, state.modal && state.modal.type !== 'request' ? here() : null); },
        'open-order': function (el) { openModal('order', { id: el.dataset.id }, state.modal && state.modal.type !== 'order' ? here() : null); },
        'open-delivery': function (el) { openModal('delivery', { id: el.dataset.id }, state.modal && state.modal.type !== 'delivery' ? here() : null); },

        'approve': function (el) {
            return run(el, 'approve' + el.dataset.id, async function () {
                await http('POST', API.approve(state.siteId, el.dataset.id), {});
                await afterMutation(['requests'], 'Request approved. You can order directly or request supplier quotations.');
            });
        },
        'reject': function (el) { openModal('reason', { kind: 'reject-request', id: el.dataset.id }, state.modal ? here() : null); },
        'postpone': function (el) { openModal('reason', { kind: 'postpone', id: el.dataset.id }, state.modal ? here() : null); },
        'cancel-request': function (el) { openModal('reason', { kind: 'cancel-request', id: el.dataset.id }, state.modal ? here() : null); },
        'abandon': function (el) { openModal('reason', { kind: 'abandon', id: el.dataset.id }, state.modal ? here() : null); },
        'cancel-order': function (el) { openModal('reason', { kind: 'cancel-order', id: el.dataset.id }, state.modal ? here() : null); },
        'close-order': function (el) { openModal('reason', { kind: 'close-order', id: el.dataset.id }, state.modal ? here() : null); },
        'confirm-reason': function (el) {
            var kind = el.dataset.kind, id = el.dataset.id, reason = (modal.querySelector('[data-f="reason"]').value || '').trim();
            return run(el, 'reason' + id, async function () {
                var site = state.siteId, text, names = ['requests'];
                if (kind === 'reject-request') { await http('POST', API.reject(site, id), { reason: reason }); text = 'Request rejected.'; }
                else if (kind === 'postpone') { await http('PATCH', API.request(site, id), { status: 'postponed', reason: reason }); text = 'Request postponed.'; }
                else if (kind === 'cancel-request') { await http('PATCH', API.request(site, id), { status: 'cancelled', reason: reason }); text = 'Request cancelled.'; }
                else if (kind === 'abandon') { await http('PATCH', API.request(site, id), { status: 'abandoned', reason: reason }); text = 'Request abandoned.'; }
                else if (kind === 'cancel-order') { await http('PATCH', API.order(site, id), { status: 'cancelled', reason: reason }); text = 'Purchase order cancelled.'; names = ['orders', 'requests']; }
                else if (kind === 'close-order') { await http('PATCH', API.order(site, id), { status: 'completed', closed_short: true, reason: reason }); text = 'Order closed with the outstanding shortage.'; names = ['orders']; }
                var back = state.modal.back; closeModal();
                await afterMutation(names, text, function () { renderChrome(); renderView(); if (back && back.type !== 'reason') { var ok = !!MODALS[back.type](back.params); if (ok) openModal(back.type, back.params, back.back); } });
            });
        },
        'resume': function (el) {
            return run(el, 'resume' + el.dataset.id, async function () {
                await http('PATCH', API.request(state.siteId, el.dataset.id), { status: 'submitted', note_event: 'Request resumed' });
                await afterMutation(['requests'], 'Request resumed and sent back for approval.');
            });
        },
        'toggle-urgent': function (el) {
            var r = reqById(el.dataset.id); if (!r) return;
            return run(el, 'urgent' + r.id, async function () {
                await http('PATCH', API.request(state.siteId, r.id), { urgent: !r.urgent });
                await afterMutation(['requests'], r.urgent ? 'Urgent flag removed.' : 'Request marked urgent.');
            });
        },
        'duplicate': function (el) {
            var r = reqById(el.dataset.id); if (!r) return;
            return run(el, 'dup' + r.id, async function () {
                var res = await http('POST', API.requests(state.siteId), {
                    items: r.items.map(function (i) { return { item_type: 'material', item_id: i.item_id, quantity: i.quantity, unit: i.unit }; }),
                    activity_id: r.activity_id == null ? null : r.activity_id, note: 'Duplicate of ' + r.reference + (r.note ? ' — ' + r.note : '')
                });
                var c = objOf(res, 'request'); closeModal(); state.filters.requests = 'active'; state.highlightId = c && c.id != null ? c.id : null;
                await afterMutation(['requests'], 'Request duplicated' + (c && c.reference ? ' as ' + c.reference : '') + '.', function () { setView('requests'); });
            });
        },

        /* edit request */
        'edit-request': function (el) {
            var r = reqById(el.dataset.id); if (!r) return;
            openModal('editRequest', { requestId: r.id, items: r.items.map(function (i) { return Object.assign({}, i); }) }, state.modal ? here() : null);
        },
        'edit-add-item': function () {
            syncEditDraft(); var sel = modal.querySelector('[data-role="edit-add"]'); if (!sel.value) return;
            var m = byId(state.materials, sel.value), p = state.modal.params;
            p.items.push({ item_type: 'material', item_id: m.id, name: m.name, unit: m.unit, quantity: m.default_quantity || 1 }); renderModal();
        },
        'edit-remove-item': function (el) { syncEditDraft(); var p = state.modal.params; p.items = p.items.filter(function (i) { return !sameId(i.item_id, el.dataset.id); }); renderModal(); },
        'save-edit': function (el) {
            syncEditDraft(); var p = state.modal.params, r = reqById(p.requestId), form = modal.querySelector('form'), note = form.querySelector('[data-f="note"]').value.trim();
            if (!p.items.length) return dialogError('A request needs at least one item. Cancel the request instead.');
            if (p.items.some(function (i) { return !(num(i.quantity) > 0); })) return dialogError('Every item needs a quantity greater than zero.');
            var changes = [];
            p.items.forEach(function (i) { var o = r.items.find(function (x) { return sameId(x.item_id, i.item_id); }); if (!o) changes.push('added ' + i.name + ' ' + qtyText(i.quantity, i.unit)); else if (o.quantity !== i.quantity) changes.push(i.name + ' ' + fmtQty(o.quantity) + ' → ' + fmtQty(i.quantity)); });
            r.items.forEach(function (o) { if (!p.items.some(function (i) { return sameId(i.item_id, o.item_id); })) changes.push('removed ' + o.name); });
            if (!changes.length && note === r.note) return dialogError('No changes to save.');
            return run(el, 'edit' + r.id, async function () {
                await http('PATCH', API.request(state.siteId, r.id), { items: p.items.map(function (i) { return { item_type: 'material', item_id: i.item_id, quantity: i.quantity, unit: i.unit }; }), note: note, change_summary: changes.join('; ') });
                var back = state.modal.back; closeModal();
                await afterMutation(['requests'], 'Request updated.', function () { renderChrome(); renderView(); openModal('request', { id: r.id }, back && back.type === 'request' ? back.back : null); });
            });
        },

        /* quotations */
        'quote-request': function (el) {
            var rid = el.dataset.id, pre = el.dataset.supplier ? [el.dataset.supplier] : [];
            var back = state.modal && state.modal.type === 'request' ? here() : (state.modal && state.modal.type === 'pickRequest' ? state.modal.back : null);
            openModal('quoteRequest', { requestId: rid, preselect: pre }, back);
        },
        'supplier-quote': function (el) {
            var ok = state.requests.filter(function (r) { return r.status === 'approved' && !orderOf(r.id); });
            if (!ok.length) { openModal('pickRequest', { supplierId: el.dataset.id }); return; }
            if (ok.length === 1 && !quotesOf(ok[0].id).some(function (q) { return sameId(q.supplier_id, el.dataset.id); })) { openModal('quoteRequest', { requestId: ok[0].id, preselect: [el.dataset.id] }); return; }
            openModal('pickRequest', { supplierId: el.dataset.id });
        },
        'send-quotes': function (el) {
            var form = quoteForm(), r = reqById(form.dataset.request), sel = selectedQuoteSuppliers(form), ta = form.querySelector('[data-f="message"]');
            var channel = currentChannel(form), requiredBy = form.querySelector('[data-f="required_by"]').value;
            clearDialogError();
            if (!sel.length) return dialogError('Select at least one supplier.');
            var alreadyAsked = sel.filter(function (s) {
                var checkbox = Array.prototype.find.call(form.querySelectorAll('input[data-f="supplier"]'), function (input) { return input.value === String(s.id); });
                return checkbox && checkbox.dataset.alreadyAsked === 'true';
            });
            if (alreadyAsked.length) return dialogError('A quotation request is already open for ' + alreadyAsked.map(function (s) { return s.name; }).join(', ') + '. Use “Record quote received” to enter their reply.');
            var missing = sel.filter(function (s) { return !supplierHasChannel(s, channel); });
            if (missing.length) return dialogError(missing.map(function (s) { return s.name; }).join(', ') + ' ' + (missing.length > 1 ? 'have' : 'has') + ' no ' + (channel === 'email' ? 'email address' : 'phone number') + ' on file for ' + channelLabel(channel) + '. Pick another channel or deselect.');
            if (!ta.value.trim()) return dialogError('The message cannot be empty.');
            var edited = ta.dataset.edited === '1', first = sel[0];
            var msgFor = function (s) {
                if (!edited) return buildQuotationMessage({ request: r, supplier: s, channel: channel, requiredBy: requiredBy });
                return ta.value.split('Dear ' + first.name + ',').join('Dear ' + s.name + ',');
            };
            return run(el, 'sendq' + r.id, async function () {
                var plan = sel.map(function (s) { return { supplier_id: s.id, message: msgFor(s) }; });
                var res = await http('POST', API.quotations(state.siteId), { request_id: r.id, channel: channel, required_by: requiredBy || null, suppliers: plan, supplier_ids: sel.map(function (s) { return s.id; }), delivery: 'simulated' });
                var created = listOf(res, ['quotations']);
                var results = await Promise.all(plan.map(function (pl) {
                    var q = created.find(function (c) { return sameId(c.supplier_id, pl.supplier_id); });
                    return sendSupplierMessage({ supplierId: pl.supplier_id, channel: channel, template: 'quotation_request', requestId: r.id, quotationId: q && q.id, message: pl.message, subject: 'Quotation request ' + r.reference + ' – ' + (state.overview.site_name || '') });
                }));
                var simulated = results.some(function (x) { return x.simulated; });
                var back = state.modal.back;
                await afterMutation(['quotations', 'requests'], 'Quotation request prepared for ' + sel.length + (sel.length === 1 ? ' supplier' : ' suppliers') + ' via ' + channelLabel(channel) + (simulated ? '. Simulated — no message was actually sent yet.' : '.'), function () {
                    renderChrome(); renderView(); openModal('request', { id: r.id }, back && back.type === 'request' ? back.back : null);
                });
            });
        },
        'record-quote-direct': function (el) {
            var form = quoteForm(), r = reqById(form && form.dataset.request), sel = form ? selectedQuoteSuppliers(form) : [];
            clearDialogError();
            if (!r) return;
            if (sel.length !== 1) return dialogError('Select one supplier whose quotation you have already received.');
            var supplier = sel[0], existing = quotesOf(r.id).find(function (q) { return sameId(q.supplier_id, supplier.id) && q.status === 'requested'; });
            if (existing) { openModal('quoteRecord', { quoteId: existing.id }, here()); return; }
            return run(el, 'recordq' + r.id + '-' + supplier.id, async function () {
                var res = await http('POST', API.quotations(state.siteId), {
                    request_id: r.id, channel: 'phone', record_only: true, delivery: 'recorded_offline',
                    suppliers: [{ supplier_id: supplier.id, message: 'Quotation received directly from supplier.' }]
                });
                var created = listOf(res, ['quotations']), q = created[0];
                if (!q) throw new Error('The quotation form could not be opened.');
                await afterMutation(['quotations'], 'Enter the quotation details received from ' + supplier.name + '.', function () {
                    openModal('quoteRecord', { quoteId: q.id }, state.modal ? here() : null);
                });
            });
        },
        'record-quote': function (el) { openModal('quoteRecord', { quoteId: el.dataset.id }, state.modal ? here() : null); },
        'save-quote': function (el) {
            var form = modal.querySelector('form'), f = readFields(form), q = quoteById(el.dataset.id), lines = readLines(form);
            clearDialogError();
            if (!(num(f.total) > 0)) return dialogError('Enter the total quotation (or unit prices).');
            if (lines.some(function (l) { return l.unit_price != null && l.unit_price < 0; })) return dialogError('Unit prices cannot be negative.');
            return run(el, 'sq' + q.id, async function () {
                await http('PATCH', API.quotation(state.siteId, q.id), {
                    status: 'received', total: num(f.total), delivery_date: f.delivery_date, payment_terms: f.payment_terms, availability: f.availability, note: f.note,
                    line_prices: lines.filter(function (l) { return l.unit_price != null; }).map(function (l) { return { item_id: l.item_id, unit_price: l.unit_price }; })
                });
                var rid = q.request_id;
                await afterMutation(['quotations'], 'Quotation recorded from ' + supplierName(q.supplier_id) + '. Compare offers and select the supplier to continue.', function () {
                    renderChrome(); renderView();
                    openModal('compare', { requestId: rid }, { type: 'request', params: { id: rid }, back: null });
                });
            });
        },
        'compare': function (el) { openModal('compare', { requestId: el.dataset.id }, state.modal && state.modal.type === 'request' ? here() : null); },
        'select-quote': function (el) {
            var q = quoteById(el.dataset.id);
            return run(el, 'selq' + q.id, async function () {
                await http('PATCH', API.quotation(state.siteId, q.id), { status: 'selected' });
                await afterMutation(['quotations'], supplierName(q.supplier_id) + ' selected. You can now create the purchase order.');
            });
        },

        /* purchase order */
        'create-po': function (el) {
            var r = reqById(el.dataset.id); if (!r) return;
            openModal('po', { requestId: r.id }, state.modal ? (state.modal.type === 'compare' ? state.modal.back : here()) : null);
        },
        'create-direct-po': function (el) {
            var r = reqById(el.dataset.id); if (!r || r.status !== 'approved' || orderOf(r.id)) return;
            openModal('po', { requestId: r.id, direct: true }, state.modal ? here() : null);
        },
        'save-po': function (el) {
            var form = modal.querySelector('form[data-form="po"]'), r = reqById(form.dataset.request), q = quoteById(form.dataset.quote), f = readFields(form), lines = readLines(form), mode = el.dataset.mode, direct = form.dataset.direct === 'true';
            var supplierId = direct ? f.supplier_id : q && q.supplier_id, supplier = byId(state.suppliers, supplierId);
            clearDialogError();
            if (!supplier) return dialogError('Select a supplier before creating the order.');
            if (lines.some(function (l) { return !(l.quantity > 0); })) return dialogError('Every line needs a quantity greater than zero.');
            if (!f.expected_date) return dialogError('Set the expected delivery date.');
            var priced = lines.every(function (l) { return l.unit_price != null; });
            if (direct && !(f.direct_confirm || []).length) return dialogError('Confirm that supplier availability and agreed terms have been checked before recording this direct order.');
            var directTotal = f.direct_total === '' || f.direct_total == null ? null : num(f.direct_total);
            if (direct && mode === 'sent' && !priced && !(directTotal > 0)) return dialogError('Enter the agreed total or unit prices before sending the direct order.');
            return run(el, 'po' + r.id, async function () {
                var res = await http('POST', API.orders(state.siteId), {
                    request_id: r.id, quotation_id: q ? q.id : null, supplier_id: supplierId, direct_order: direct, expected_date: f.expected_date, payment_terms: f.payment_terms, note: f.note, status: mode === 'sent' ? 'sent' : 'draft',
                    total: direct && directTotal > 0 ? directTotal : (priced ? null : (q ? q.total : null)),
                    items: lines.map(function (l) { var it = r.items.find(function (i) { return sameId(i.item_id, l.item_id); }); return { item_type: 'material', item_id: origId(r.items, l.item_id), quantity: l.quantity, unit: it ? it.unit : '', unit_price: l.unit_price }; })
                });
                var o = objOf(res, 'order'), note = '';
                if (mode === 'sent') { var r2 = await sendSupplierMessage({ supplierId: supplierId, channel: supplier.email ? 'email' : 'sms', template: 'purchase_order', requestId: r.id, orderId: o.id, message: 'Purchase order ' + (o.reference || '') }); note = r2.simulated ? ' Supplier notification is simulated.' : ''; }
                closeModal();
                await afterMutation(['orders', 'quotations', 'requests'], (direct ? 'Direct order ' : 'Purchase order ') + (o.reference || '') + (mode === 'sent' ? ' created and sent.' : ' saved as draft.') + note, function () { renderChrome(); renderView(); if (o.id != null) openModal('order', { id: o.id }); });
            });
        },
        'send-order': function (el) {
            var o = orderById(el.dataset.id); if (!o) return;
            return run(el, 'so' + o.id, async function () {
                var s = byId(state.suppliers, o.supplier_id), r = await sendSupplierMessage({ supplierId: o.supplier_id, channel: s && s.email ? 'email' : 'sms', template: 'purchase_order', requestId: o.request_id, orderId: o.id, message: 'Purchase order ' + o.reference });
                await http('PATCH', API.order(state.siteId, o.id), { status: 'sent', event: 'Order sent to supplier' + (r.simulated ? ' (simulated)' : '') });
                await afterMutation(['orders'], o.reference + ' marked as sent.' + (r.simulated ? ' Supplier notification is simulated.' : ''));
            });
        },
        'commit-order': function (el) { openModal('commit', { orderId: el.dataset.id }, state.modal ? here() : null); },
        'save-commit': function (el) {
            var o = orderById(el.dataset.id), f = readFields(modal.querySelector('form'));
            return run(el, 'cm' + o.id, async function () {
                await http('PATCH', API.order(state.siteId, o.id), { status: 'committed', committed_delivery_date: f.committed_delivery_date || o.expected_date, commitment_note: f.commitment_note });
                var back = state.modal.back; closeModal();
                await afterMutation(['orders'], supplierName(o.supplier_id) + ' has committed to ' + o.reference + '.', function () { renderChrome(); renderView(); if (back && back.type === 'order') openModal('order', back.params, back.back); });
            });
        },
        'request-balance': function (el) { openModal('balance', { orderId: el.dataset.id }, state.modal ? here() : null); },
        'send-balance': function (el) {
            var form = modal.querySelector('form'), o = orderById(form.dataset.order), channel = currentChannel(form), msg = form.querySelector('[data-f="message"]').value.trim(), s = byId(state.suppliers, o.supplier_id);
            clearDialogError();
            if (!s || !supplierHasChannel(s, channel)) return dialogError('The supplier has no ' + (channel === 'email' ? 'email address' : 'phone number') + ' on file for ' + channelLabel(channel) + '.');
            if (!msg) return dialogError('The message cannot be empty.');
            return run(el, 'bal' + o.id, async function () {
                var r = await sendSupplierMessage({ supplierId: s.id, channel: channel, template: 'balance_request', orderId: o.id, requestId: o.request_id, message: msg, subject: 'Balance delivery – ' + o.reference });
                await http('PATCH', API.order(state.siteId, o.id), { event: 'Balance requested from supplier via ' + channelLabel(channel) + (r.simulated ? ' (simulated)' : '') });
                var back = state.modal.back; closeModal();
                await afterMutation(['orders'], 'Balance request prepared for ' + s.name + '.' + (r.simulated ? ' Simulated — no message was actually sent yet.' : ''), function () { renderChrome(); renderView(); if (back && back.type === 'order') openModal('order', back.params, back.back); });
            });
        },

        /* delivery */
        'receive': function (el) { openModal('receive', { orderId: el.dataset.id }, state.modal && state.modal.type === 'order' ? here() : null); },
        'save-receive': function (el) {
            var form = modal.querySelector('form'), o = orderById(form.dataset.order), f = readFields(form), lines = readLines(form);
            clearDialogError();
            var items = lines.filter(function (l) { return num(l.received) > 0; });
            if (!items.length) return dialogError('Enter the received quantity for at least one item.');
            if (lines.some(function (l) { return num(l.received) < 0 || num(l.damaged) < 0; })) return dialogError('Quantities cannot be negative.');
            if (items.some(function (l) { return num(l.damaged) > num(l.received); })) return dialogError('Damaged quantity cannot be more than received.');
            return run(el, 'rcv' + o.id, async function () {
                var res = await http('POST', API.deliveries(state.siteId), {
                    order_id: o.id, received_at: f.received_at || todayISO(), delivery_note_ref: f.delivery_note_ref, notes: f.notes,
                    items: items.map(function (l) { return { item_id: origId(o.items, l.item_id), received: num(l.received), damaged: num(l.damaged), rejected: 0, accepted: 0, over_delivery_action: l.over_delivery_action || '' }; })
                });
                var d = objOf(res, 'delivery'); closeModal();
                await afterMutation(['deliveries', 'orders'], 'Delivery recorded. Inspect it to accept or reject the quantities.', function () {
                    renderChrome(); renderView(); if (d.id != null && can('canInspectDelivery')) openModal('inspect', { deliveryId: d.id });
                });
            });
        },
        'inspect': function (el) { openModal('inspect', { deliveryId: el.dataset.id }, state.modal && state.modal.type !== 'inspect' ? here() : null); },
        'save-inspect': function (el) {
            var form = modal.querySelector('form'), d = byId(state.deliveries, form.dataset.delivery), o = orderById(d.order_id), f = readFields(form), lines = readLines(form), decision = el.dataset.decision;
            clearDialogError();
            if (el.disabled) return;
            return run(el, 'insp' + d.id, async function () {
                var res = await http('POST', API.accept(state.siteId, d.id), {
                    decision: decision, condition: f.condition, quality: f.quality, notes: f.notes,
                    items: lines.map(function (l) { return { item_id: origId(d.items, l.item_id), accepted: num(l.accepted), rejected: num(l.rejected), damaged_action: l.damaged_action || '', over_delivery_action: l.over_delivery_action || '' }; })
                });
                closeModal();
                await refresh(['deliveries', 'orders']);
                var out = outstandingLines(orderById(o.id) || o);
                var text = decision === 'accept' ? 'Delivery accepted.' : decision === 'reject' ? 'Delivery rejected.' : 'Delivery partially accepted.';
                if (out.length) text += ' Still outstanding: ' + out.map(function (l) { return qtyText(l.outstanding, l.unit) + ' ' + l.name.toLowerCase(); }).join(', ') + '.';
                else text += ' All ordered quantities are now accounted for.';
                setFlash('success', text); renderChrome(); renderView(); openModal('order', { id: o.id });
            });
        },

        /* suppliers */
        'contact': function (el) { openModal('contact', { id: el.dataset.id }, state.modal ? here() : null); },
        'view-supplier': function (el) {
            if (SUPPLIER_ROUTE) { window.location.href = SUPPLIER_ROUTE.replace(':id', encodeURIComponent(el.dataset.id)); return; }
            openModal('supplier', { id: el.dataset.id }, state.modal ? here() : null);
        },

        /* drawer */
        'add-draft-material': function (el) { addDraftItem(el.dataset.id, num(el.dataset.qty)); renderDrawerSuggestions(); renderDrawerSelected(); updateSubmitState(); },
        'open-material-picker': function () { openModal('materialPicker'); },
        'add-supplier': function (el) { openSupplierCreate(el.dataset.id, el.dataset.returnType); },
        'pick-po-supplier': function (el) { openModal('supplierPicker', { requestId: el.dataset.id }, here()); },
        'select-po-supplier': function (el) {
            var requestId = state.modal && state.modal.params.requestId;
            openModal('po', { requestId: requestId, direct: true, supplierId: el.dataset.id });
        },
        'modal-close': function () { closeModal(); },
        'remove-draft-material': function (el) { state.draft.items = state.draft.items.filter(function (i) { return !sameId(i.item_id, el.dataset.id); }); renderDrawerSuggestions(); renderDrawerSelected(); updateSubmitState(); },
        'add-custom-material': function (el) {
            var nameInput = document.getElementById('customMaterialName'), categoryInput = document.getElementById('customMaterialCategory'), unitInput = document.getElementById('customMaterialUnit');
            var name = nameInput.value.trim(), category = categoryInput.value.trim() || 'Other', unit = unitInput.value.trim();
            if (!name || !unit) { setFlash('error', 'Enter a material name and unit before adding it.'); return; }
            return run(el, 'new-material-' + lc(name), async function () {
                var result = await http('POST', API.materials(state.siteId), { name: name, category: category, unit: unit });
                var material = normMaterial(objOf(result, 'material'));
                var existing = byId(state.materials, material.id);
                if (existing) material = existing; else state.materials.push(material);
                addDraftItem(material.id, 1);
                nameInput.value = ''; categoryInput.value = ''; unitInput.value = '';
                renderDrawerSuggestions(); renderDrawerSelected(); updateSubmitState();
            });
        }
    };

    function syncEditDraft() {
        var p = state.modal && state.modal.params; if (!p || !p.items) return;
        modal.querySelectorAll('[data-line-row]').forEach(function (row) {
            var it = p.items.find(function (i) { return sameId(i.item_id, row.dataset.lineRow); }), q = row.querySelector('[data-k="quantity"]');
            if (it && q) it.quantity = num(q.value);
        });
    }

    /* ======================================================================
     * 21. Events (delegated; all bound with an AbortController signal)
     * ==================================================================== */
    function closeMenus(except) {
        panel.querySelectorAll('details.proc-menu[open]').forEach(function (d) { if (!except || !d.contains(except)) d.removeAttribute('open'); });
    }
    function onClick(e) {
        var t = e.target;
        closeMenus(t);
        if (t === modal) { closeModal(); return; }
        if (t === backdrop) { if (!modal.hidden) closeModal(); else closeDrawer(); return; }
        var closer = t.closest('[data-proc-close]');
        if (closer) { closer.dataset.procClose === 'drawer' ? closeDrawer() : closeModal(); return; }
        if (t.closest('#submitRequestBtn')) { submitDraft(); return; }
        var tab = t.closest('[data-proc-view]');
        if (tab && root.contains(tab)) { setView(tab.dataset.procView); return; }
        var a = t.closest('[data-proc-action]');
        if (a && panel.contains(a) && ACTIONS[a.dataset.procAction]) {
            e.preventDefault();
            if (a.disabled) return;
            var menuEl = a.closest('details.proc-menu'); if (menuEl) menuEl.removeAttribute('open');
            ACTIONS[a.dataset.procAction](a);
        }
    }
    function onInput(e) {
        var t = e.target;
        if (t.id === 'materialSearch' && state.draft) { state.draft.search = t.value; renderDrawerSuggestions(); return; }
        if (t.id === 'requestNote' && state.draft) { state.draft.note = t.value; return; }
        if (t.dataset.draftQty != null && t.dataset.draftQty !== '' && state.draft) {
            var it = state.draft.items.find(function (i) { return sameId(i.item_id, t.dataset.draftQty); }); if (it) it.quantity = t.value === '' ? 0 : num(t.value); return;
        }
        if (t.dataset.draftUnit != null && t.dataset.draftUnit !== '' && state.draft) {
            var u = state.draft.items.find(function (i) { return sameId(i.item_id, t.dataset.draftUnit); }); if (u) u.unit = t.value; return;
        }
        var live = t.dataset.live;
        if (live === 'quote-message') { t.dataset.edited = '1'; }
        else if (live === 'po-total') updatePOTotal();
        else if (live === 'quote-total') updateQuoteTotal();
        else if (live === 'receive') updateReceiveFlags();
        else if (live === 'inspect') updateInspectState();
    }
    function onChange(e) {
        var t = e.target;
        if (t.matches && t.matches('[data-quote-sort]')) {
            var list = modal.querySelector('[data-supplier-sort-list]');
            if (list) Array.prototype.slice.call(list.children).sort(function (a, b) {
                if (t.value === 'name') return a.dataset.supplierName.localeCompare(b.dataset.supplierName);
                if (t.value === 'preferred') return Number(b.dataset.supplierPreferred) - Number(a.dataset.supplierPreferred) || a.dataset.supplierName.localeCompare(b.dataset.supplierName);
                return Number(b.dataset.supplierRank) - Number(a.dataset.supplierRank) || a.dataset.supplierName.localeCompare(b.dataset.supplierName);
            }).forEach(function (item) { list.appendChild(item); });
            return;
        }
        if (t.matches && t.matches('[data-supplier-picker-sort]')) {
            var supplierList = modal.querySelector('[data-supplier-picker-list]');
            if (supplierList) Array.prototype.slice.call(supplierList.children).sort(function (a, b) {
                if (t.value === 'name') return a.dataset.supplierName.localeCompare(b.dataset.supplierName);
                if (t.value === 'preferred') return Number(b.dataset.supplierPreferred) - Number(a.dataset.supplierPreferred) || a.dataset.supplierName.localeCompare(b.dataset.supplierName);
                return Number(b.dataset.supplierRank) - Number(a.dataset.supplierRank) || a.dataset.supplierName.localeCompare(b.dataset.supplierName);
            }).forEach(function (item) { supplierList.appendChild(item); });
            return;
        }
        if (t.id === 'requestPhase' && state.draft) {
            state.draft.phase = t.value;
            state.draft.activity_id = '';
            renderDrawer(); return;
        }
        if (t.id === 'requestActivity' && state.draft) {
            state.draft.activity_id = t.value;
            var act = draftActivity();
            if (act) state.draft.phase = act.phase || state.draft.phase;
            renderDrawer(); return;
        }
        if (t.dataset.f === 'supplier_id' && t.closest('form[data-form="po"]')) {
            var selectedSupplier = byId(state.suppliers, t.value), terms = modal.querySelector('[data-f="payment_terms"]');
            if (selectedSupplier && terms) terms.value = selectedSupplier.payment_terms || '';
        }
        if (t.closest && t.closest('form[data-form="quote-request"]') && (t.dataset.f === 'supplier' || t.dataset.f === 'channel' || t.dataset.f === 'required_by')) { updateQuoteMessage(false); return; }
        if (t.dataset.live === 'inspect-reset') {
            var row = t.closest('.proc-recv-row'), d = byId(state.deliveries, modal.querySelector('form').dataset.delivery);
            var item = { received: num(row.dataset.received), damaged: num(row.dataset.damaged) };
            var da = row.querySelector('[data-k="damaged_action"]'), oa = row.querySelector('[data-k="over_delivery_action"]');
            var def = inspectDefaults(d, item, num(row.dataset.outstanding), oa ? oa.value : 'hold', da ? da.value : 'reject');
            row.querySelector('[data-k="accepted"]').value = def.accepted; row.querySelector('[data-k="rejected"]').value = def.rejected; updateInspectState();
        }
        if (t.dataset.live === 'receive') updateReceiveFlags();
    }
    function onKeydown(e) {
        if (e.key === 'Escape') {
            var open = panel.querySelector('details.proc-menu[open]');
            if (open) { open.removeAttribute('open'); open.querySelector('summary').focus(); return; }
            if (!modal.hidden) { closeModal(); e.stopPropagation(); return; }
            if (drawer.getAttribute('aria-hidden') === 'false') { closeDrawer(); return; }
        }
        if (e.key === 'Tab') {
            var box = !modal.hidden ? modal : (drawer.getAttribute('aria-hidden') === 'false' ? drawer : null); if (!box) return;
            var f = Array.prototype.filter.call(box.querySelectorAll('a[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),select:not([disabled]),textarea:not([disabled]),summary,[tabindex]:not([tabindex="-1"])'), function (x) { return x.offsetParent !== null || x === document.activeElement; });
            if (!f.length) return;
            var first = f[0], last = f[f.length - 1];
            if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
            else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        }
        var tab = e.target.closest && e.target.closest('.con-proc-tab');
        if (tab && (e.key === 'ArrowRight' || e.key === 'ArrowLeft')) {
            var i = VIEWS.indexOf(tab.dataset.procView), n = VIEWS[(i + (e.key === 'ArrowRight' ? 1 : VIEWS.length - 1)) % VIEWS.length];
            setView(n); var nt = root.querySelector('[data-proc-view="' + n + '"]'); if (nt) nt.focus(); e.preventDefault();
        }
    }

    /* ======================================================================
     * 22. Init (idempotent; rebinding if the DOM was replaced)
     * ==================================================================== */
    function isActive() {
        var tab = document.getElementById(CONFIG.tabId);
        return (tab && tab.getAttribute('aria-selected') === 'true') || panel.classList.contains('is-active') || (panel.offsetParent !== null && !panel.hidden);
    }
    function init() {
        var r = document.getElementById(CONFIG.rootId); if (!r) return;
        if (root === r && ctrl) { if (isActive()) ensureLoaded(); return; }
        if (ctrl) ctrl.abort();
        ctrl = new AbortController(); var o = { signal: ctrl.signal };
        root = r; panel = r.closest('[data-panel="procurement"]') || r.parentElement;
        drawer = panel.querySelector('#procRequestDrawer'); backdrop = panel.querySelector('#procurementBackdrop'); modal = panel.querySelector('#procDetailModal');
        if (!drawer || !backdrop || !modal) { console.warn('[Procurement] Required drawer/backdrop/modal markup not found.'); return; }
        state = freshState(); state.siteId = root.dataset.siteId || '1';
        panel.addEventListener('click', onClick, o);
        panel.addEventListener('input', onInput, o);
        panel.addEventListener('change', onChange, o);
        panel.addEventListener('keydown', onKeydown, o);
        backdrop.addEventListener('click', function (event) {
            if (event.target !== backdrop) return;
            if (!modal.hidden) closeModal();
            else if (drawer.getAttribute('aria-hidden') === 'false') closeDrawer();
        }, o);
        backdrop.addEventListener('wheel', function (event) { event.preventDefault(); }, { passive: false, signal: ctrl.signal });
        backdrop.addEventListener('touchmove', function (event) { event.preventDefault(); }, { passive: false, signal: ctrl.signal });
        var tab = document.getElementById(CONFIG.tabId);
        if (tab) tab.addEventListener('click', function () { setTimeout(function () { if (isActive()) ensureLoaded(); }, 0); }, o);
        document.addEventListener('uoms:procurement:activate', function () { ensureLoaded(); }, o);
        renderChrome(); renderView();
        if (isActive()) ensureLoaded();
    }

    /* ======================================================================
     * 24. Boot
     * ==================================================================== */
    window[GUARD] = { init: init };
    window.initializeConstructionProcurement = init;
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
    else init();

    
})();
})();
