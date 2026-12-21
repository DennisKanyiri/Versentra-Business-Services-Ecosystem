/*
 * UOMS — Property Management module client logic.
 * Everything lives inside initializeRealEstate() so the dashboard's dynamic
 * page loader can call it after injecting real_estate.html, safely and
 * repeatedly. No DOMContentLoaded dependency; lifecycle hooks are exposed
 * through the RealEstateLifecycle namespace.
 */

window.RealEstateLifecycle = window.RealEstateLifecycle || (() => {
  const listeners = new Map();
  return {
    on(eventName, callback) {
      if (typeof callback !== "function") throw new TypeError("Lifecycle hook must be a function.");
      if (!listeners.has(eventName)) listeners.set(eventName, new Set());
      listeners.get(eventName).add(callback);
      return () => this.off(eventName, callback);
    },
    off(eventName, callback) {
      listeners.get(eventName)?.delete(callback);
    },
    emit(eventName, detail) {
      document.dispatchEvent(new CustomEvent(`realestate:${eventName}`, { detail }));
      listeners.get(eventName)?.forEach(callback => {
        try {
          callback(detail);
        } catch (error) {
          console.error(`Real-estate lifecycle hook failed: ${eventName}`, error);
        }
      });
    },
  };
})();

function initializeRealEstate() {
  //openAddPropertyForm
  const root = document.getElementById("realEstatePage");
  if (!root) return;

  if (root.dataset.initialized === "true") {
    loadOverview();
    return;
  }
  root.dataset.initialized = "true";

  // ---------------------------------------------------------------------
  // STATE
  // ---------------------------------------------------------------------
  const state = {
    view: "overview",          // 'overview' | 'property'
    meta: null,
    properties: [],
    propertyFilters: { q: "", status: "active" },
    searchDebounceTimer: null,
    propertyImageObserver: null,

    currentPropertyId: null,
    currentPropertyDetail: null,
    propertyPolicies: null,
    policySetupRequired: false,
    activeTab: "overview",
    buildings: [],
    units: [],
    propertyUnits: [],
    tenants: [],
    leases: [],
    expenses: [],
    unitFilters: { building_id: "", status: "all" },
    expandedBuildingId: null,

    selectedUnitId: null,
    currentUnitDetail: null,
    generatedUnitNumbers: [],   // [{number, editableInputEl}] built at generate time
    targetBuildingIdForUnits: null,

    propertyFormMode: "add",
    propertyActionId: null,
    unitFormMode: "generate",
    selectedTenant: null,
    selectedExpense: null,
    expenseSelectedUnitIds: [],
    selectedLease: null,
  };

  const $ = (id) => document.getElementById(id);
  let mainContentModalState = null;

  function updateMainContentModalBounds(mainContent) {
    const mainBounds = mainContent.getBoundingClientRect();
    const topbar = document.querySelector(".topbar");
    const topbarBottom = topbar ? topbar.getBoundingClientRect().bottom : 0;
    const left = Math.max(0, mainBounds.left);
    const right = Math.min(window.innerWidth, mainBounds.right);
    const top = Math.max(0, mainBounds.top, topbarBottom);
    const bottom = Math.min(window.innerHeight, mainBounds.bottom);
    const width = Math.max(0, right - left);
    const height = Math.max(0, bottom - top);

    mainContent.style.setProperty("--re-modal-area-left", `${left}px`);
    mainContent.style.setProperty("--re-modal-area-top", `${top}px`);
    mainContent.style.setProperty("--re-modal-area-width", `${width}px`);
    mainContent.style.setProperty("--re-modal-area-height", `${height}px`);
    mainContent.style.setProperty("--re-modal-center-x", `${left + width / 2}px`);
    mainContent.style.setProperty("--re-modal-center-y", `${top + height / 2}px`);
  }

  function showMainContentModal(overlayEl, modalEl, trigger = null) {
    const mainContent = document.getElementById("mainContent");
    if (!mainContent) {
      showToast("The main content area is unavailable.");
      return;
    }

    if (!mainContentModalState) {
      mainContentModalState = {
        mainContent,
        documentElementOverflow: document.documentElement.style.overflow,
        bodyOverflow: document.body.style.overflow,
        mainContentOverflow: mainContent.style.overflow,
        windowScrollY: window.scrollY,
        mainContentScrollTop: mainContent.scrollTop,
        resizeHandler: null,
      };
      document.documentElement.style.overflow = "hidden";
      document.body.style.overflow = "hidden";
      mainContent.style.overflow = "hidden";
      mainContent.classList.add("re-property-modal-open");
      mainContentModalState.resizeHandler = () => updateMainContentModalBounds(mainContent);
      window.addEventListener("resize", mainContentModalState.resizeHandler);
    }

    modalEl._mainContentScrollLock = mainContent;
    updateMainContentModalBounds(mainContent);
    showOverlayAndModal(overlayEl, modalEl, trigger);
  }

  function hideMainContentModal(overlayEl, modalEl, restoreFocusEl) {
    hideOverlayAndModal(overlayEl, modalEl, restoreFocusEl);
    const mainContent = modalEl && modalEl._mainContentScrollLock;
    if (!mainContent || !mainContentModalState || mainContentModalState.mainContent !== mainContent) return;

    const savedState = mainContentModalState;
    mainContentModalState = null;
    modalEl._mainContentScrollLock = null;
    mainContent.classList.remove("re-property-modal-open");
    mainContent.style.overflow = savedState.mainContentOverflow;
    mainContent.scrollTop = savedState.mainContentScrollTop;
    mainContent.style.removeProperty("--re-modal-area-left");
    mainContent.style.removeProperty("--re-modal-area-top");
    mainContent.style.removeProperty("--re-modal-area-width");
    mainContent.style.removeProperty("--re-modal-area-height");
    mainContent.style.removeProperty("--re-modal-center-x");
    mainContent.style.removeProperty("--re-modal-center-y");
    document.documentElement.style.overflow = savedState.documentElementOverflow;
    document.body.style.overflow = savedState.bodyOverflow;
    if (savedState.resizeHandler) window.removeEventListener("resize", savedState.resizeHandler);
    window.scrollTo(0, savedState.windowScrollY);
  }

  const els = {
    breadcrumbs: $("reBreadcrumbs"),
    overviewView: $("reOverviewView"),
    searchInput: $("rePropertySearchInput"),
    statusFilter: $("rePropertyStatusFilter"),
    loadingState: $("rePropertyLoadingState"),
    errorState: $("rePropertyErrorState"),
    emptyState: $("rePropertyEmptyState"),
    grid: $("rePropertyGrid"),

    propertyView: $("rePropertyView"),
    propertyTitle: $("rePropertyTitle"),
    propertySubtitle: $("rePropertySubtitle"),
    tabs: root.querySelectorAll(".re-tab"),
    panels: root.querySelectorAll(".re-tab-panel"),

    panelOverview: $("rePanelOverview"),
    buildingsList: $("reBuildingsList"),
    unitBuildingFilter: $("reUnitBuildingFilter"),
    unitStatusFilter: $("reUnitStatusFilter"),
    unitsGrid: $("reUnitsGrid"),
    tenantsList: $("reTenantsList"),
    leaseStatusFilter: $("reLeaseStatusFilter"),
    leasesList: $("reLeasesList"),
    maintenanceList: $("reMaintenanceList"),
    expensesList: $("reExpensesList"),
    utilitiesList: $("reUtilitiesList"),

    unitDrawerOverlay: $("reUnitDrawerOverlay"),
    unitDrawer: $("reUnitDrawer"),
    unitDrawerTitle: $("reUnitDrawerTitle"),
    unitDrawerSub: $("reUnitDrawerSub"),
    unitDrawerBody: $("reUnitDrawerBody"),
    assignTenantBtn: $("reAssignTenantBtn"),
    terminateLeaseBtn: $("reTerminateLeaseBtn"),

    propFormOverlay: $("rePropertyFormOverlay"),
    propFormModal: $("rePropertyFormModal"),
    propFormTitle: $("rePropertyFormTitle"),
    propForm: $("rePropertyForm"),

    buildingFormOverlay: $("reBuildingFormOverlay"),
    buildingFormModal: $("reBuildingFormModal"),
    buildingForm: $("reBuildingForm"),

    unitFormOverlay: $("reUnitFormOverlay"),
    unitFormModal: $("reUnitFormModal"),
    suggestedNumbers: $("reSuggestedNumbers"),

    leaseFormOverlay: $("reLeaseFormOverlay"),
    leaseFormModal: $("reLeaseFormModal"),
    leaseForm: $("reLeaseForm"),

    policiesOverlay: $("rePoliciesOverlay"),
    policiesModal: $("rePoliciesModal"),
    policiesForm: $("rePoliciesForm"),
    policiesRequiredNotice: $("rePoliciesRequiredNotice"),
    stkConfigOverlay: $("reStkConfigOverlay"),
    stkConfigModal: $("reStkConfigModal"),

    maintenanceFormOverlay: $("reMaintenanceFormOverlay"),
    maintenanceFormModal: $("reMaintenanceFormModal"),
    maintenanceForm: $("reMaintenanceForm"),

    expenseFormOverlay: $("reExpenseFormOverlay"),
    expenseFormModal: $("reExpenseFormModal"),
    expenseForm: $("reExpenseForm"),
    expenseDetailsOverlay: $("reExpenseDetailsOverlay"),
    expenseDetailsModal: $("reExpenseDetailsModal"),
    expenseDetailsBody: $("reExpenseDetailsBody"),
    expenseAllocationMode: $("reExpenseAllocationMode"),
    expenseUnitSelection: $("reExpenseUnitSelection"),

    leaseDetailsOverlay: $("reLeaseDetailsOverlay"),
    leaseDetailsModal: $("reLeaseDetailsModal"),
    leaseDetailsBody: $("reLeaseDetailsBody"),
    leasePaymentOverlay: $("reLeasePaymentOverlay"),
    leasePaymentModal: $("reLeasePaymentModal"),
    leasePaymentForm: $("reLeasePaymentForm"),
    leaseRenewOverlay: $("reLeaseRenewOverlay"),
    leaseRenewModal: $("reLeaseRenewModal"),
    leaseRenewForm: $("reLeaseRenewForm"),

    propertyImageInput: $("rePropertyImageInput"),
    tenantDetailsOverlay: $("reTenantDetailsOverlay"),
    tenantDetailsModal: $("reTenantDetailsModal"),
    tenantDetailsBody: $("reTenantDetailsBody"),
    tenantInviteMessage: $("reTenantInviteMessage"),

    toast: $("reToast"),
  };

  // ---------------------------------------------------------------------
  // API HELPERS
  // ---------------------------------------------------------------------
  const API_BASE = "/real-estate/api";
  //console.log("API BASE:", API_BASE);
  async function apiGet(path) {
    const url = `${API_BASE}${path}`;
    //console.log("GET:", url);
    const res = await fetch(url);
    //console.log("STATUS:", res.status, url);
    const text = await res.text();
    //console.log("RESPONSE :", text);

    let json;

    try {
        json = JSON.parse(text);
    } catch {
        throw new Error(
            `Expected JSON from ${url}, received: ${text.slice(0, 200)}`
        );
    }

    if (!res.ok || json.status === "error") {
        throw new Error(
            json.message || `Request failed: ${res.status}`
        );
    }

    return json.data;
}

  async function apiSend(path, method, body) {
    const res = await fetch(`${API_BASE}${path}`, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    const json = await res.json();
    if (!res.ok || json.status === "error") {
      if (json.code === "operating_unit_limit_reached" && typeof window.handleOperatingUnitLimit === "function") {
        window.handleOperatingUnitLimit(json);
        throw new Error("No property was created. Upgrade the workspace plan, then try again.");
      }
      throw new Error(json.message || "Request failed.");
    }
    return json.data;
  }

  async function apiUpload(path, files) {
    const body = new FormData();
    files.forEach(file => body.append("images", file));
    const res = await fetch(`${API_BASE}${path}`, { method: "POST", body });
    const json = await res.json();
    if (!res.ok || json.status === "error") {
      throw new Error(json.message || "Image upload failed.");
    }
    return json.data;
  }

  // ---------------------------------------------------------------------
  // OVERLAY / MODAL HELPER — see users.js for the full rationale: never
  // set aria-hidden on a subtree that still contains the focused element.
  // ---------------------------------------------------------------------
 function getFocusableElement(el) {
    if (!el || !document.contains(el)) return null;
    if (el.hidden) return null;
    if (el.matches("[disabled]")) return null;

    return el;
}

function hideOverlayAndModal(overlayEl, modalEl, restoreFocusEl) {
    if (!modalEl || !overlayEl) return;

    const active = document.activeElement;

    // Save a safe return target.
    const returnTarget =
        getFocusableElement(restoreFocusEl) ||
        modalEl._focusReturnTarget;

    // IMPORTANT:
    // Move focus outside the modal BEFORE aria-hidden/inert/hidden.
    if (modalEl.contains(active)) {
        if (returnTarget) {
            returnTarget.focus({ preventScroll: true });
        } else if (document.body) {
            document.body.focus({ preventScroll: true });
        }
    }

    // Now it is safe to hide the subtree.
    modalEl.setAttribute("aria-hidden", "true");
    modalEl.setAttribute("inert", "");
    modalEl.hidden = true;
    overlayEl.hidden = true;

    modalEl._focusReturnTarget = null;

    if (returnTarget && document.contains(returnTarget)) {
        returnTarget.focus({ preventScroll: true });
    }
}

function showOverlayAndModal(overlayEl, modalEl, trigger = null) {
    if (!overlayEl || !modalEl) return;

    const activeTrigger =
        getFocusableElement(trigger) ||
        (
            document.activeElement &&
            !modalEl.contains(document.activeElement)
                ? document.activeElement
                : null
        );

    modalEl._focusReturnTarget = activeTrigger;

    overlayEl.hidden = false;

    modalEl.hidden = false;
    modalEl.removeAttribute("aria-hidden");
    modalEl.removeAttribute("inert");

    // Focus the first sensible control after opening.
    requestAnimationFrame(() => {
        const firstFocusable = modalEl.querySelector(
            'input:not([disabled]), select:not([disabled]), textarea:not([disabled]), button:not([disabled])'
        );

        if (firstFocusable) {
            firstFocusable.focus({ preventScroll: true });
        }
    });
}

  // ---------------------------------------------------------------------
  // TOAST
  // ---------------------------------------------------------------------
  let toastTimer = null;
  function showToast(message, kind) {
    els.toast.textContent = message;
    els.toast.className = "re-toast" + (kind ? ` re-toast-${kind}` : "");
    els.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { els.toast.hidden = true; }, 2600);
  }

  // ---------------------------------------------------------------------
  // FORMAT HELPERS
  // ---------------------------------------------------------------------
  function money(n) {
    if (n === null || n === undefined || n === "") return "—";
    return "KES " + Number(n).toLocaleString("en-KE", { maximumFractionDigits: 0 });
  }
  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str == null ? "" : String(str);
    return div.innerHTML;
  }
  function populateSelect(selectEl, options, allLabel) {
    const current = selectEl.value;
    selectEl.innerHTML = "";
    if (allLabel !== null && allLabel !== undefined) {
      const optAll = document.createElement("option");
      optAll.value = "";
      optAll.textContent = allLabel;
      selectEl.appendChild(optAll);
    }
    options.forEach(opt => {
      const o = document.createElement("option");
      o.value = opt.value;
      o.textContent = opt.label;
      selectEl.appendChild(o);
    });
    if ([...selectEl.options].some(o => o.value === current)) selectEl.value = current;
  }
  function statusBadgeClass(status) {
    const map = {
      occupied: "re-badge-good", active: "re-badge-good", vacant: "re-badge-neutral",
      available: "re-badge-info", maintenance: "re-badge-warn", expiring_soon: "re-badge-warn",
      expired: "re-badge-danger", terminated: "re-badge-neutral", reserved: "re-badge-info",
      under_renovation: "re-badge-warn", inactive: "re-badge-neutral", completed: "re-badge-good",
      reported: "re-badge-danger", in_progress: "re-badge-warn",
    };
    return map[status] || "re-badge-neutral";
  }
  function humanizeStatus(status) {
    return (status || "").replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
  }
  function canProperty(permissionCode) {
    return Boolean(state.currentPropertyDetail?.ui_permissions?.[permissionCode]);
  }
  function dlRow(label, value) {
    return `<div class="re-dl-row"><div class="re-dl-label">${escapeHtml(label)}</div><div class="re-dl-value">${value === null || value === undefined || value === "" ? "—" : escapeHtml(value)}</div></div>`;
  }

  // ---------------------------------------------------------------------
  // BREADCRUMBS
  // ---------------------------------------------------------------------
  function renderBreadcrumbs() {
    if (state.view === "overview") {
      els.breadcrumbs.innerHTML = `<span class="current">Property Management</span>`;
      return;
    }
    const propName = state.currentPropertyDetail ? escapeHtml(state.currentPropertyDetail.name) : "…";
    els.breadcrumbs.innerHTML = `
      <button type="button" data-action="go-overview">Property Management</button>
      <span class="sep">/</span>
      <span class="current">${propName}</span>
    `;
    els.breadcrumbs.querySelector('[data-action="go-overview"]').addEventListener("click", goToOverview);
  }

  // ---------------------------------------------------------------------
  // OVERVIEW VIEW (Property Management landing page)
  // ---------------------------------------------------------------------
  function setPropertyListViewState(view) {
    els.loadingState.hidden = view !== "loading";
    els.errorState.hidden = view !== "error";
    els.emptyState.hidden = view !== "empty";
    els.grid.hidden = view !== "ready";
  }

  async function loadOverview() {
    try {
      const meta = state.meta || await apiGet("/meta");
      state.meta = meta;
      populateSelect($("rePropFormType"), meta.property_types.map(t => ({ value: t, label: t })), null);
      populateSelect($("reUnitFormType"), meta.unit_types.map(t => ({ value: t, label: t })), null);
      populateSelect($("reManualUnitType"), meta.unit_types.map(t => ({ value: t, label: t })), null);
      populateSelect($("reBuildingFormType"), meta.unit_types.map(t => ({ value: t, label: t })), null);
      populateSelect($("reMaintenancePriority"), meta.maintenance_priorities.map(t => ({ value: t, label: t })), null);
      populateSelect($("reExpenseCategory"), meta.expense_categories.map(t => ({ value: t, label: t })), null);
      populateSelect($("reLeasePaymentMethod"), meta.payment_methods.map(value => ({ value, label: value })), null);
      populateSelect($("reLeaseMoveInMethod"), meta.payment_methods.map(value => ({ value, label: value })), null);
      populateSelect($("reLeaseRenewFrequency"), meta.payment_frequencies.map(value => ({ value, label: value })), null);
    } catch (err) {
      console.error(err);
    }
    await loadProperties();
  }

  async function loadProperties() {
    setPropertyListViewState("loading");
    try {
      const params = new URLSearchParams();
      if (state.propertyFilters.q) params.set("q", state.propertyFilters.q);
      params.set("status", state.propertyFilters.status);
      const properties = await apiGet(`/properties?${params.toString()}`);
      state.properties = properties;
      if (!properties.length) {
        setPropertyListViewState("empty");
      } else {
        setPropertyListViewState("ready");
        renderPropertyGrid();
        observePropertyImages();
      }
    } catch (err) {
      console.error(err);
      setPropertyListViewState("error");
    }
  }

  function propertyCardHtml(p) {
    const occPct = Math.min(p.occupancy_rate || 0, 100);
    const imageUrl = p.viewing_image || p.image;
    const imageActions = p.status === "active" ? (p.images || []).map(image => `
      <button type="button" data-action="set-viewing-image" data-property-id="${escapeHtml(p.id)}" data-image-id="${escapeHtml(image.id)}">
        Set as customer-app image
      </button>
    `).join("") : "";
    const propertyActions = p.status === "archived"
      ? `<button type="button" data-action="restore-property" data-property-id="${escapeHtml(p.id)}">Restore property</button>
         <button type="button" class="re-property-menu-danger" data-action="permanently-delete-property" data-property-id="${escapeHtml(p.id)}">Permanently delete property &amp; contents</button>`
      : `<button type="button" data-action="upload-property-images" data-property-id="${escapeHtml(p.id)}">Upload photos</button>
         ${imageActions}
         <button type="button" class="re-property-menu-danger" data-action="delete-property" data-property-id="${escapeHtml(p.id)}">Archive property</button>`;
    return `
      <div class="re-property-card" data-property-id="${escapeHtml(p.id)}" tabindex="0" role="button" aria-label="Open ${escapeHtml(p.name)}">
        <div class="re-property-image" ${imageUrl ? `data-image="${escapeHtml(imageUrl)}"` : ""}>
          <span class="re-property-type">${escapeHtml(p.type)}</span>
          <div class="re-property-actions">
            <button type="button" class="re-property-menu-trigger" aria-label="More actions for ${escapeHtml(p.name)}" aria-expanded="false" data-action="property-menu">
              <span aria-hidden="true"> <i class="fa-solid fa-ellipsis-vertical"></i></span>
            </button>
            <div class="re-property-menu" hidden>
              ${propertyActions}
            </div>
          </div>
        </div>
        <div class="re-property-body">
          <div class="re-property-name">${escapeHtml(p.name)} ${p.status !== "active" ? `<span class="re-badge re-badge-neutral">${p.status}</span>` : ""}</div>
          <div class="re-property-loc">${escapeHtml(p.address)}</div>
          <div class="re-property-stats">
            <span><span class="k">Buildings</span><span class="v">${p.buildings}</span></span>
            <span><span class="k">Units</span><span class="v">${p.units}</span></span>
            <span><span class="k">Occupied</span><span class="v">${p.occupied}</span></span>
            <span><span class="k">Vacant</span><span class="v">${p.vacant}</span></span>
          </div>
          <div class="re-occupancy-bar"><div class="fill" style="width:${occPct}%"></div></div>
          <div class="re-property-footer">
            <span>${p.occupancy_rate}% occupied</span>
            <span>${money(p.expected_rent)} expected</span>
          </div>
        </div>
      </div>
    `;
  }

  function renderPropertyGrid() {
    els.grid.innerHTML = state.properties.map(propertyCardHtml).join("");
  }

  function observePropertyImages() {
    state.propertyImageObserver?.disconnect();
    const imageCards = els.grid.querySelectorAll(".re-property-image[data-image]");
    const loadImage = element => {
      const imageUrl = element.dataset.image;
      if (!imageUrl) return;
      element.style.backgroundImage =
        `linear-gradient(180deg,rgba(15,23,42,.08),rgba(15,23,42,.48)),url("${imageUrl.replace(/["\\\n\r]/g, "\\$&")}")`;
      element.removeAttribute("data-image");
    };
    if (!("IntersectionObserver" in window)) {
      imageCards.forEach(loadImage);
      return;
    }
    state.propertyImageObserver = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (!entry.isIntersecting) return;
        loadImage(entry.target);
        state.propertyImageObserver.unobserve(entry.target);
      });
    }, { rootMargin: "160px" });
    imageCards.forEach(element => state.propertyImageObserver.observe(element));
  }

  function onSearchInput() {
    clearTimeout(state.searchDebounceTimer);
    state.searchDebounceTimer = setTimeout(() => {
      state.propertyFilters.q = els.searchInput.value.trim();
      loadProperties();
    }, 350);
  }

  function onStatusFilterChange() {
    state.propertyFilters.status = els.statusFilter.value;
    loadProperties();
  }

  // ---------------------------------------------------------------------
  // VIEW SWITCHING
  // ---------------------------------------------------------------------
  function goToOverview() {
    state.view = "overview";
    state.currentPropertyId = null;
    state.currentPropertyDetail = null;
    els.overviewView.hidden = false;
    els.propertyView.hidden = true;
    renderBreadcrumbs();
    loadProperties();
  }

  async function openProperty(propertyId) {
    state.view = "property";
    state.currentPropertyId = propertyId;
    state.activeTab = "overview";
    state.unitFilters.building_id = "";
    state.expandedBuildingId = null;
    els.unitBuildingFilter.value = "";
    els.overviewView.hidden = true;
    els.propertyView.hidden = false;
    renderBreadcrumbs();
    switchTab("overview");
    await loadPropertyWorkspace(propertyId);
  }

  async function loadPropertyWorkspace(propertyId) {
    try {
      const [property, buildings, propertyUnits, policies] = await Promise.all([
        apiGet(`/properties/${propertyId}`),
        apiGet(`/properties/${propertyId}/buildings`),
        apiGet(`/properties/${propertyId}/units`),
        apiGet(`/properties/${propertyId}/policies`),
      ]);
      state.currentPropertyDetail = property;
      state.propertyPolicies = policies;
      state.policySetupRequired = !policies.configured && property.status !== "archived" &&
        canProperty("property.properties.edit");
      state.buildings = buildings;
      state.propertyUnits = propertyUnits;
      renderBreadcrumbs();

      els.propertyTitle.textContent = property.name;
      els.propertySubtitle.textContent = `${property.address} · ${property.type}`;
      const isArchived = property.status === "archived";
      root.querySelector('[data-action="edit-property"]').hidden = isArchived || !canProperty("property.properties.edit");
      root.querySelector('[data-action="property-policies"]').hidden = isArchived || !canProperty("property.properties.edit");
      root.querySelector('[data-action="add-building"]').hidden = isArchived || !canProperty("property.units.manage");
      root.querySelector('[data-action="add-unit"]').hidden = isArchived || !canProperty("property.units.manage");
      root.querySelector('[data-action="add-maintenance"]').hidden = isArchived || !canProperty("property.maintenance.create");
      root.querySelector('[data-action="add-expense"]').hidden = isArchived || !canProperty("finance.create");

      populateSelect(els.unitBuildingFilter, buildings.map(b => ({ value: b.id, label: b.name })), "All buildings");
      populateSelect($("reUnitFormBuilding"), buildings.map(b => ({ value: b.id, label: b.name })), null);
      els.unitBuildingFilter.value = state.unitFilters.building_id || "";

      renderOverviewPanel(property, buildings);
      await loadUnitsPanel();
      renderBuildingsPanel(buildings);
      if (state.policySetupRequired) openPropertyPolicies(true);
    } catch (err) {
      console.error(err);
      showToast("Unable to load this property.", "error");
    }
  }

  // ---------- Overview tab ----------
  function renderOverviewPanel(property, buildings) {
    els.panelOverview.innerHTML = `
      <div class="re-section">
        <h3 class="re-section-title">Property details</h3>
        <div class="re-dl">
          ${dlRow("Name", property.name)}
          ${dlRow("Type", property.type)}
          ${dlRow("Location", property.address)}
          ${dlRow("GPS", (property.latitude && property.longitude) ? `${property.latitude}, ${property.longitude}` : "Not set")}
          ${dlRow("Description", property.description)}
          ${dlRow("Status", humanizeStatus(property.status))}
        </div>
      </div>
      <div class="re-section">
        <h3 class="re-section-title">Financial snapshot</h3>
        <div class="re-dl">
          ${dlRow("Expected rent", money(property.expected_rent))}
          ${dlRow("Collected", money(property.collected_rent))}
          ${dlRow("Outstanding", money(property.outstanding_rent))}
          ${dlRow("Expenses", money(property.expenses))}
          ${dlRow("Net income", money(property.net_income))}
        </div>
      </div>
      <p class="re-muted">${buildings.length} building(s) · Use the tabs above to manage buildings, units, tenants, leases, maintenance and expenses.</p>
    `;
  }

  // ---------- Buildings tab ----------
  function renderBuildingsPanel(buildings) {
    if (!buildings.length) {
      els.buildingsList.innerHTML = `<p class="re-muted">No buildings yet. Use "+ Building" above to add one.</p>`;
      return;
    }
    els.buildingsList.innerHTML = buildings.map(b => `
      <button type="button" class="re-row re-building-row" data-building-id="${escapeHtml(b.id)}">
        <div class="re-row-main">
          <div class="re-row-title">${escapeHtml(b.name)}</div>
          <div class="re-row-meta">${b.floors} floor(s) · ${b.units} unit(s) · ${b.occupied} occupied · ${b.vacant} vacant</div>
        </div>
        <div class="re-row-side">
          <div class="amt">${b.occupancy_rate}%</div>
          <div class="re-muted">occupied</div>
        </div>
      </button>
    `).join("");
  }

  // ---------- Units tab ----------
  async function loadUnitsPanel() {
    if (!state.currentPropertyId) return;
    try {
      const params = new URLSearchParams();
      if (state.unitFilters.status && state.unitFilters.status !== "all") params.set("status", state.unitFilters.status);
      let units = await apiGet(`/properties/${state.currentPropertyId}/units?${params.toString()}`);
      if (state.unitFilters.building_id) units = units.filter(u => u.building_id === state.unitFilters.building_id);
      state.units = units;
      renderUnitsGrid();
    } catch (err) {
      els.unitsGrid.innerHTML = `<p class="re-muted">Unable to load units.</p>`;
    }
  }

  function unitCardHtml(u) {
    const isOccupied = u.status === "occupied";
    return `
      <div class="re-unit-card" data-unit-id="${u.id}" tabindex="0" role="button" aria-label="Unit ${escapeHtml(u.unit_number)}">
        <div class="num">${escapeHtml(u.unit_number)}</div>
        <div class="type">${escapeHtml(u.unit_type)} · ${escapeHtml(u.building_name || "Standalone unit")} · Floor ${u.floor}</div>
        <div class="rent">${money(u.effective_rent ?? u.rent)} / mo total</div>
        ${u.expense_total_monthly ? `<div class="re-muted">${money(u.rent)} base + ${money(u.expense_total_monthly)} applied expenses</div>` : ""}
        ${isOccupied ? `<div class="re-muted" style="margin-top:4px;">${escapeHtml(u.current_tenant_name || "")}</div>` : ""}
        <div class="status-row"><span class="re-badge ${statusBadgeClass(u.status)}">${humanizeStatus(u.status)}</span></div>
      </div>
    `;
  }

  function renderUnitsGrid() {
    if (!state.units.length) {
      els.unitsGrid.innerHTML = `<p class="re-muted">No units match this filter.</p>`;
      return;
    }
    const standaloneUnits = state.units.filter(unit => !unit.building_id);
    const grouped = new Map();
    state.units.filter(unit => unit.building_id).forEach(unit => {
      const key = unit.building_id;
      if (!grouped.has(key)) grouped.set(key, []);
      grouped.get(key).push(unit);
    });
    const standaloneHtml = standaloneUnits.length ? `
      <section class="re-standalone-units">
        <h3 class="re-section-title">Standalone units</h3>
        <div class="re-units-grid">${standaloneUnits.map(unitCardHtml).join("")}</div>
      </section>
    ` : "";
    const buildingHtml = [...grouped.entries()].map(([buildingId, units]) => {
      const building = state.buildings.find(item => item.id === buildingId);
      const name = building ? building.name : "Unassigned units";
      const expanded = buildingId === state.expandedBuildingId;
      return `
        <section class="re-building-accordion ${expanded ? "expanded" : ""}">
          <div class="re-building-accordion-header">
            <button type="button" class="re-building-accordion-trigger" aria-expanded="${expanded}" data-building-id="${escapeHtml(buildingId)}">
              <span class="re-building-accordion-chevron" aria-hidden="true">›</span>
              <span><strong>${escapeHtml(name)}</strong><small>${units.length} unit(s) · click to ${expanded ? "collapse" : "expand"}</small></span>
            </button>
            ${state.currentPropertyDetail?.status !== "archived" && canProperty("property.units.manage") ? `<button type="button" class="re-building-accordion-action" data-action="generate-building-units" data-building-id="${escapeHtml(buildingId)}">Generate similar units</button>` : ""}
          </div>
          <div class="re-building-accordion-content" ${expanded ? "" : "hidden"}>
            <div class="re-units-grid">${units.map(unitCardHtml).join("")}</div>
          </div>
        </section>
      `;
    }).join("");
    els.unitsGrid.innerHTML = standaloneHtml + buildingHtml;
  }

  function onUnitBuildingFilterChange() {
    state.unitFilters.building_id = els.unitBuildingFilter.value;
    loadUnitsPanel();
  }
  function onUnitStatusFilterChange() {
    state.unitFilters.status = els.unitStatusFilter.value;
    loadUnitsPanel();
  }

  // ---------- Tenants tab ----------
  async function loadTenantsPanel() {
    try {
      const tenants = await apiGet(`/properties/${state.currentPropertyId}/tenants`);
      state.tenants = tenants;
      if (!tenants.length) {
        els.tenantsList.innerHTML = `<p class="re-muted">No active tenants yet.</p>`;
        return;
      }
      els.tenantsList.innerHTML = tenants.map(t => `
        <button type="button" class="re-row re-tenant-row" data-tenant-id="${escapeHtml(t.id)}">
          <div class="re-row-main">
            <div class="re-row-title">${escapeHtml(t.name)}</div>
            <div class="re-row-meta">${escapeHtml(t.tenant_number || "Tenant number pending")} · ${escapeHtml(t.unit_reference || t.unit_number || "")} · ${escapeHtml(t.phone)}</div>
          </div>
          <span class="re-badge ${t.user_linked ? "re-badge-good" : "re-badge-warn"}">${t.user_linked ? "App linked" : "Invite tenant"}</span>
        </button>
      `).join("");
    } catch (err) {
      els.tenantsList.innerHTML = `<p class="re-muted">Unable to load tenants.</p>`;
    }
  }

  function openTenantDetails(tenant) {
    state.selectedTenant = tenant;
    $("reTenantDetailsTitle").textContent = tenant.name;
    els.tenantDetailsBody.innerHTML = `
      <div class="re-dl">
        ${dlRow("Tenant number", tenant.tenant_number)}
        ${dlRow("Unit reference", tenant.unit_reference || tenant.unit_number)}
        ${dlRow("Invitation code", tenant.invitation_code)}
        ${dlRow("Phone", tenant.phone)}
        ${dlRow("Email", tenant.email)}
        ${dlRow("Account", tenant.user_linked ? "Linked to UOMS" : "Not registered / linked")}
        ${tenant.current_lease ? dlRow("Current rent", money(tenant.current_lease.rent)) : ""}
        ${tenant.current_lease ? dlRow("Lease dates", `${tenant.current_lease.start_date} to ${tenant.current_lease.end_date || "Open-ended"}`) : ""}
        ${tenant.current_lease ? dlRow("Payment frequency", tenant.current_lease.payment_frequency) : ""}
      </div>
    `;
    $("reTenantAccountNotice").textContent = tenant.user_linked
      ? "This tenant is linked to a UOMS user account."
      : "No UOMS account is linked to this tenant yet. Share the invitation code over WhatsApp so they can join.";
    els.tenantInviteMessage.value =
      `Hello ${tenant.name}, you are invited to join ${root.dataset.orgName || "our property"} as a tenant. ` +
      `Your unit is ${tenant.unit_reference || tenant.unit_number}. Use invitation code ${tenant.invitation_code} to connect your account.`;
    showMainContentModal(els.tenantDetailsOverlay, els.tenantDetailsModal);
  }

  function closeTenantDetails() {
    hideMainContentModal(
      els.tenantDetailsOverlay,
      els.tenantDetailsModal,
      els.tenantsList.querySelector(`[data-tenant-id="${state.selectedTenant?.id || ""}"]`)
    );
    state.selectedTenant = null;
  }

  function openTenantWhatsApp(message) {
    const tenant = state.selectedTenant;
    if (!tenant) return;
    if (!tenant.phone) {
      showToast("This tenant has no phone number for WhatsApp.", "error");
      return;
    }
    if (!message) {
      return;
    }
    let phone = String(tenant.phone).trim();
    let digits = phone.replace(/\D/g, "");
    if (phone.startsWith("+")) {
      // wa.me expects the international number without a leading plus.
    } else if (digits.startsWith("00")) {
      digits = digits.slice(2);
    } else if (digits.startsWith("0")) {
      // Local Kenyan numbers are stored in national format in this release.
      digits = `254${digits.slice(1)}`;
    }
    if (digits.length < 8 || digits.length > 15) {
      showToast("Use a valid phone number with its country code for WhatsApp.", "error");
      return;
    }
    const url = `https://wa.me/${digits}?text=${encodeURIComponent(message)}`;
    window.open(url, "_blank", "noopener,noreferrer");
  }

  function sendTenantMessage() {
    const tenant = state.selectedTenant;
    const message = els.tenantInviteMessage.value.trim();
    if (!message) {
      showToast("Enter a message first.", "error");
      return;
    }
    if (!tenant?.mobile_linked) {
      showToast("This tenant must connect their UOMS mobile account before in-app messaging is available.", "error");
      return;
    }
    const messages = window.UOMSCustomerMessages;
    if (!messages || typeof messages.openForTenant !== "function") {
      showToast("Customer messages are unavailable. Refresh the dashboard and try again.", "error");
      return;
    }
    if (!messages.canReply) {
      showToast("You do not have permission to reply to tenant messages.", "error");
      return;
    }
    closeTenantDetails();
    messages.openForTenant({
      tenantId: tenant.system_tenant_id || tenant.id,
      propertyId: state.currentPropertyId,
      draft: message,
    });
  }

  function shareTenantInvitation() {
    const tenant = state.selectedTenant;
    if (!tenant) return;
    openTenantWhatsApp(
      `Hello ${tenant.name}, use invitation code ${tenant.invitation_code} to join ` +
      `${root.dataset.orgName || "our property"} as a tenant in unit ${tenant.unit_reference || tenant.unit_number}.`
    );
  }

  // ---------- Leases tab ----------
  async function loadLeasesPanel() {
    try {
      const status = els.leaseStatusFilter.value || "active";
      const leases = await apiGet(`/properties/${state.currentPropertyId}/leases?status=${encodeURIComponent(status)}`);
      state.leases = leases;
      if (!leases.length) {
        els.leasesList.innerHTML = `<p class="re-muted">${status === "archived" ? "No archived leases." : "No leases found."}</p>`;
        return;
      }
      els.leasesList.innerHTML = leases.map(l => `
        <button type="button" class="re-row re-lease-row" data-lease-id="${escapeHtml(l.id)}">
          <div class="re-row-main">
            <div class="re-row-title">${escapeHtml(l.tenant_name)} — Unit ${escapeHtml(l.unit_number)}
              <span class="re-badge ${statusBadgeClass(l.status)}">${humanizeStatus(l.status)}</span>
            </div>
            <div class="re-row-meta">${escapeHtml(l.start_date)} to ${escapeHtml(l.end_date || "—")} · ${escapeHtml(l.payment_frequency || "Monthly")} · ${money(l.payment_summary?.remaining_due)} due this period</div>
          </div>
          <div class="re-row-side"><div class="amt">${money(l.rent)}</div><div class="re-muted">/ ${escapeHtml(l.payment_frequency || "month")}</div></div>
        </button>
      `).join("");
    } catch (err) {
      els.leasesList.innerHTML = `<p class="re-muted">Unable to load leases.</p>`;
    }
  }

  function openLeaseDetails(leaseId) {
    const lease = state.leases?.find(item => item.id === leaseId);
    if (!lease) return;
    state.selectedLease = lease;
    $("reLeaseDetailsTitle").textContent = `${lease.tenant_name} · Unit ${lease.unit_number}`;
    const summary = lease.payment_summary || {};
    const paymentRows = (lease.payments || []).slice().reverse().map(payment => `
      <div class="re-row re-payment-history-row">
        <div class="re-row-main">
          <div class="re-row-title">${escapeHtml(payment.period || "Rent payment")} · ${escapeHtml(payment.method || "")}</div>
          <div class="re-row-meta">${escapeHtml(payment.date || "")}${payment.reference ? ` · ${escapeHtml(payment.reference)}` : ""}</div>
        </div>
        <div class="re-row-side"><div class="amt">${money(payment.amount)}</div></div>
      </div>
    `).join("");
    els.leaseDetailsBody.innerHTML = `
      <div class="re-dl">
        ${dlRow("Status", humanizeStatus(lease.status))}
        ${dlRow("Lease term", `${lease.start_date} to ${lease.end_date || "Open-ended"}`)}
        ${dlRow("Rent per period", money(lease.rent))}
        ${dlRow("Payment frequency", lease.payment_frequency || "Monthly")}
        ${dlRow("Current period", summary.period)}
        ${dlRow("Amount due", money(summary.amount_due))}
        ${dlRow("Paid this period", money(summary.paid_for_period))}
        ${dlRow("Remaining this period", money(summary.remaining_due))}
        ${dlRow("Available credit", money(summary.credit_balance))}
      </div>
      <div class="re-section">
        <h3 class="re-section-title">Payment history</h3>
        ${paymentRows || `<p class="re-muted">No payments recorded for this lease.</p>`}
      </div>
    `;
    const active = lease.status === "active" || lease.status === "expiring_soon";
    root.querySelector('[data-action="record-lease-payment"]').hidden = !active || !canProperty("property.rent.collect");
    root.querySelector('[data-action="renew-lease"]').hidden = !active || !canProperty("property.leases.terminate");
    root.querySelector('[data-action="terminate-selected-lease"]').hidden = !active || !canProperty("property.leases.terminate");
    showMainContentModal(els.leaseDetailsOverlay, els.leaseDetailsModal);
  }

  function closeLeaseDetails() {
    hideMainContentModal(els.leaseDetailsOverlay, els.leaseDetailsModal,
      els.leasesList.querySelector(`[data-lease-id="${state.selectedLease?.id || ""}"]`));
    state.selectedLease = null;
  }

  function leasePeriods(frequency) {
    const anchor = new Date(`${state.meta?.today || new Date().toISOString().slice(0, 10)}T00:00:00Z`);
    const periods = [];
    if (frequency === "Daily") {
      for (let offset = -7; offset <= 7; offset += 1) {
        const point = new Date(anchor);
        point.setUTCDate(point.getUTCDate() + offset);
        periods.push(point.toISOString().slice(0, 10));
      }
    } else if (frequency === "Weekly") {
      const monday = new Date(anchor);
      monday.setUTCDate(monday.getUTCDate() - ((monday.getUTCDay() + 6) % 7));
      for (let offset = -8; offset <= 8; offset += 1) {
        const point = new Date(monday);
        point.setUTCDate(point.getUTCDate() + offset * 7);
        const thursday = new Date(point);
        thursday.setUTCDate(thursday.getUTCDate() + 3);
        const weekYear = thursday.getUTCFullYear();
        const weekOneMonday = new Date(Date.UTC(weekYear, 0, 4));
        weekOneMonday.setUTCDate(weekOneMonday.getUTCDate() - ((weekOneMonday.getUTCDay() + 6) % 7));
        const weekNumber = Math.round((point - weekOneMonday) / 604800000) + 1;
        periods.push(`${weekYear}-W${String(weekNumber).padStart(2, "0")}`);
      }
    } else if (frequency === "Quarterly") {
      const startQuarter = Math.floor(anchor.getUTCMonth() / 3);
      for (let offset = -4; offset <= 4; offset += 1) {
        const point = new Date(Date.UTC(anchor.getUTCFullYear(), (startQuarter + offset) * 3, 1));
        periods.push(`Q${Math.floor(point.getUTCMonth() / 3) + 1} ${point.getUTCFullYear()}`);
      }
    } else if (frequency === "Annually") {
      for (let offset = -2; offset <= 3; offset += 1) periods.push(String(anchor.getUTCFullYear() + offset));
    } else {
      for (let offset = -3; offset <= 3; offset += 1) {
        const point = new Date(Date.UTC(anchor.getUTCFullYear(), anchor.getUTCMonth() + offset, 1));
        periods.push(point.toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" }));
      }
    }
    return periods;
  }

  function openLeasePaymentForm() {
    const lease = state.selectedLease;
    if (!lease) return;
    $("reLeasePaymentType").value = "rent";
    const periods = leasePeriods(lease.payment_frequency || "Monthly");
    const currentPeriod = lease.payment_summary?.period;
    populateSelect($("reLeasePaymentPeriod"), periods.map(period => ({ value: period, label: period })), null);
    if (periods.includes(currentPeriod)) $("reLeasePaymentPeriod").value = currentPeriod;
    $("reLeasePaymentAmount").value = lease.payment_summary?.remaining_due || "";
    $("reLeasePaymentMethod").value = "Cash";
    $("reLeasePaymentDate").value = state.meta?.today || new Date().toISOString().slice(0, 10);
    $("reLeasePaymentReference").value = "";
    $("reLeasePaymentSurplus").value = "carry";
    $("reLeasePaymentWaiveLateFee").checked = false;
    $("reLeaseWaiveLateFeeWrap").hidden = true;
    refreshLeasePaymentPeriod();
    hideOverlayAndModal(els.leaseDetailsOverlay, els.leaseDetailsModal);
    showOverlayAndModal(els.leasePaymentOverlay, els.leasePaymentModal);
  }

  async function refreshLeasePaymentPeriod() {
    const lease = state.selectedLease;
    if (!lease) return;
    try {
      const dateValue = $("reLeasePaymentDate").value || state.meta?.today || new Date().toISOString().slice(0, 10);
      const paymentType = $("reLeasePaymentType").value;
      const period = $("reLeasePaymentPeriod").value;
      const summary = await apiGet(`/leases/${lease.id}/payments?type=${paymentType}&period=${encodeURIComponent(period)}&as_of=${encodeURIComponent(dateValue)}`);
      state.leasePaymentPeriodSummary = summary;
      const waived = paymentType === "rent" && $("reLeasePaymentWaiveLateFee").checked;
      const feeIncluded = waived ? 0 : Number(summary.late_fee_due || 0);
      const dueNow = Number(summary.base_amount_due || 0) + feeIncluded;
      const remaining = Math.max(dueNow - Number(summary.paid_for_period || 0) - Number(summary.credit_balance || 0), 0);
      const periodLabel = paymentType === "deposit" ? "Security deposit" : summary.period;
      const reason = paymentType === "deposit"
        ? `${money(summary.base_amount_due)} security deposit`
        : `${money(summary.rent_due || 0)} rent + ${money(summary.service_charge_due || 0)} service charge + ` +
          `${money(summary.allocated_expenses_due || 0)} allocated expenses + ${money(feeIncluded)} late penalty`;
      $("reLeasePaymentDueNotice").textContent =
        `${periodLabel} is due by ${summary.due_date}: ${reason} = ${money(dueNow)}. ` +
        `${money(summary.paid_for_period)} paid and ${money(summary.credit_balance)} credit leave ${money(remaining)} to collect` +
        `${summary.late_fee_due && waived ? `; the ${money(summary.late_fee_due)} penalty is waived for this rent period` : ""}.`;
      $("reLeasePaymentPeriodField").hidden = paymentType === "deposit";
      $("reLeaseWaiveLateFeeWrap").hidden = paymentType === "deposit" || !summary.late_fee_due;
      $("reLeasePaymentAmount").value = remaining || "";
    } catch (err) {
      showToast(err.message || "Unable to calculate the selected rent period.", "error");
    }
  }

  function closeLeasePaymentForm() {
    hideOverlayAndModal(els.leasePaymentOverlay, els.leasePaymentModal);
    if (state.selectedLease) openLeaseDetails(state.selectedLease.id);
  }

  async function onLeasePaymentSubmit(event) {
    event.preventDefault();
    const lease = state.selectedLease;
    if (!lease) return;
    try {
      const payment = await apiSend(`/leases/${lease.id}/payments`, "POST", {
        period: $("reLeasePaymentPeriod").value,
        payment_type: $("reLeasePaymentType").value,
        amount: Number($("reLeasePaymentAmount").value),
        method: $("reLeasePaymentMethod").value,
        date: $("reLeasePaymentDate").value,
        reference: $("reLeasePaymentReference").value.trim() || null,
        surplus_action: $("reLeasePaymentSurplus").value,
        waive_late_fee: $("reLeasePaymentWaiveLateFee").checked,
      });
      hideOverlayAndModal(els.leasePaymentOverlay, els.leasePaymentModal);
      showToast(`Payment recorded. ${payment.credit_issued ? `${money(payment.credit_issued)} carried forward.` : ""}`, "success");
      await loadLeasesPanel();
      openLeaseDetails(lease.id);
      await loadPropertyWorkspace(state.currentPropertyId);
    } catch (err) {
      showToast(err.message || "Unable to record payment.", "error");
    }
  }

  function openLeaseRenewForm() {
    const lease = state.selectedLease;
    if (!lease) return;
    const start = lease.end_date
      ? new Date(`${lease.end_date}T00:00:00Z`)
      : new Date(`${state.meta?.today || new Date().toISOString().slice(0, 10)}T00:00:00Z`);
    if (lease.end_date) start.setUTCDate(start.getUTCDate() + 1);
    $("reLeaseRenewStart").value = start.toISOString().slice(0, 10);
    $("reLeaseRenewEnd").value = "";
    $("reLeaseRenewRent").value = lease.rent;
    populateSelect($("reLeaseRenewFrequency"),
      (state.meta?.payment_frequencies || []).map(value => ({ value, label: value })), null);
    const currentPolicyFrequency = state.propertyPolicies?.configuration?.rent_schedule?.frequency || lease.payment_frequency || "Monthly";
    $("reLeaseRenewFrequency").value = currentPolicyFrequency;
    $("reLeaseRenewFrequency").disabled = Boolean(state.propertyPolicies?.configuration?.rent_schedule?.frequency);
    $("reLeaseRenewNoticeDate").value = state.meta?.today || new Date().toISOString().slice(0, 10);
    $("reLeaseRenewCreditNotice").textContent = lease.payment_summary?.credit_balance
      ? `${money(lease.payment_summary.credit_balance)} tenant credit will carry forward to the renewed lease.`
      : "Any tenant credit balance will carry forward to the renewed lease.";
    hideOverlayAndModal(els.leaseDetailsOverlay, els.leaseDetailsModal);
    showOverlayAndModal(els.leaseRenewOverlay, els.leaseRenewModal);
  }

  function closeLeaseRenewForm() {
    hideOverlayAndModal(els.leaseRenewOverlay, els.leaseRenewModal);
    if (state.selectedLease) openLeaseDetails(state.selectedLease.id);
  }

  async function onLeaseRenewSubmit(event) {
    event.preventDefault();
    const lease = state.selectedLease;
    if (!lease) return;
    try {
      const result = await apiSend(`/leases/${lease.id}/renew`, "POST", {
        start_date: $("reLeaseRenewStart").value,
        end_date: $("reLeaseRenewEnd").value || null,
        rent: Number($("reLeaseRenewRent").value),
        payment_frequency: $("reLeaseRenewFrequency").value,
        adjustment_notice_date: $("reLeaseRenewNoticeDate").value || null,
      });
      hideOverlayAndModal(els.leaseRenewOverlay, els.leaseRenewModal);
      state.selectedLease = null;
      window.RealEstateLifecycle.emit("lease.renewed", result);
      showHookWarnings(result.hook_errors);
      showToast("Lease renewed. Any remaining credit was carried forward.", "success");
      els.leaseStatusFilter.value = "active";
      await loadLeasesPanel();
      await loadPropertyWorkspace(state.currentPropertyId);
      openLeaseDetails(result.lease.id);
    } catch (err) {
      showToast(err.message || "Unable to renew lease.", "error");
    }
  }

  async function terminateSelectedLease() {
    const lease = state.selectedLease;
    if (!lease || !window.confirm(`Terminate the lease for ${lease.tenant_name} in unit ${lease.unit_number}?`)) return;
    try {
      const result = await apiSend(`/leases/${lease.id}/terminate`, "POST");
      hideOverlayAndModal(els.leaseDetailsOverlay, els.leaseDetailsModal);
      state.selectedLease = null;
      window.RealEstateLifecycle.emit("lease.terminated", result);
      showHookWarnings(result.hook_errors);
      showToast(result.tenant?.status === "archived"
        ? "Lease terminated; tenant moved to archived tenants and the unit is now vacant."
        : "Lease terminated. Unit is now vacant.", "success");
      els.leaseStatusFilter.value = "active";
      await loadLeasesPanel();
      await loadPropertyWorkspace(state.currentPropertyId);
    } catch (err) {
      showToast(err.message || "Unable to terminate lease.", "error");
    }
  }

  // ---------- Maintenance tab ----------
  async function loadMaintenancePanel() {
    try {
      const records = await apiGet(`/properties/${state.currentPropertyId}/maintenance`);
      if (!records.length) {
        els.maintenanceList.innerHTML = `<p class="re-muted">No maintenance records.</p>`;
        return;
      }
      els.maintenanceList.innerHTML = records.map(m => `
        <div class="re-row" data-maintenance-id="${m.id}">
          <div class="re-row-main">
            <div class="re-row-title">${escapeHtml(m.issue)} <span class="re-badge ${statusBadgeClass(m.status)}">${humanizeStatus(m.status)}</span></div>
            <div class="re-row-meta">Unit ${escapeHtml(m.unit_number || "—")} · ${escapeHtml(m.priority)} priority · Reported ${escapeHtml(m.reported_date)}</div>
          </div>
          <div class="re-row-side">
            <select class="re-select re-maintenance-status-select" data-id="${m.id}">
              ${["reported", "acknowledged", "assigned", "in_progress", "awaiting_parts", "completed"].map(s =>
                `<option value="${s}" ${s === m.status ? "selected" : ""}>${humanizeStatus(s)}</option>`).join("")}
            </select>
          </div>
        </div>
      `).join("");
      els.maintenanceList.querySelectorAll(".re-maintenance-status-select").forEach(sel => {
        sel.disabled = state.currentPropertyDetail?.status === "archived" || !canProperty("property.maintenance.close");
        sel.addEventListener("click", (e) => e.stopPropagation());
        sel.addEventListener("change", async (e) => {
          e.stopPropagation();
          try {
            await apiSend(`/maintenance/${sel.dataset.id}`, "PUT", { status: sel.value });
            showToast("Maintenance status updated.", "success");
            loadPropertyWorkspace(state.currentPropertyId); // refresh open-maintenance metric too
          } catch (err) {
            showToast("Unable to update status.", "error");
          }
        });
      });
    } catch (err) {
      els.maintenanceList.innerHTML = `<p class="re-muted">Unable to load maintenance records.</p>`;
    }
  }

  // ---------- Expenses tab ----------
  async function loadExpensesPanel() {
    try {
      const expenses = await apiGet(`/properties/${state.currentPropertyId}/expenses`);
      state.expenses = expenses;
      if (!expenses.length) {
        els.expensesList.innerHTML = `<p class="re-muted">No expenses recorded.</p>`;
        return;
      }
      els.expensesList.innerHTML = expenses.map(e => `
        <button type="button" class="re-row re-expense-row" data-expense-id="${escapeHtml(e.id)}">
          <div class="re-row-main">
            <div class="re-row-title">${escapeHtml(e.category)}</div>
            <div class="re-row-meta">${escapeHtml(e.supplier || "—")} · ${escapeHtml(e.date)} · ${escapeHtml(e.frequency || (e.recurring ? "Monthly" : "One-time"))} · ${expenseAllocationLabel(e)}</div>
          </div>
          <div class="re-row-side"><div class="amt">${money(e.amount)}</div></div>
        </button>
      `).join("");
    } catch (err) {
      els.expensesList.innerHTML = `<p class="re-muted">Unable to load expenses.</p>`;
    }
  }

  function expenseAllocationLabel(expense) {
    const count = (expense.unit_ids || []).length;
    if (expense.unit_id) return "1 unit";
    if (expense.allocation_mode === "all") return "All units";
    if (expense.allocation_mode === "include") return `Included for ${count} unit(s)`;
    if (expense.allocation_mode === "exclude") return `All except ${count} unit(s)`;
    return "Not applied to rent";
  }

  function renderExpenseUnitSelection() {
    const mode = els.expenseAllocationMode.value;
    const needsSelection = mode === "include" || mode === "exclude";
    const recoveryDescription = state.selectedExpense?.allocation_basis === "split"
      ? "The expense cost is divided across affected active leases."
      : "The configured amount is charged to each affected active lease.";
    els.expenseUnitSelection.hidden = !needsSelection;
    $("reExpenseAllocationHelp").textContent = mode === "exclude"
      ? `Select units to exclude. ${recoveryDescription}`
      : mode === "include"
        ? `Select units to include. ${recoveryDescription}`
        : mode === "all"
          ? recoveryDescription
          : "This expense remains a property cost and is not added to unit rent.";
    if (!needsSelection) {
      els.expenseUnitSelection.innerHTML = "";
      return;
    }
    const selected = new Set(state.expenseSelectedUnitIds);
    els.expenseUnitSelection.innerHTML = state.propertyUnits.map(unit => `
      <label class="re-expense-unit-option">
        <input type="checkbox" value="${escapeHtml(unit.id)}" ${selected.has(unit.id) ? "checked" : ""}>
        <span><strong>${escapeHtml(unit.unit_number)}</strong> · ${escapeHtml(unit.building_name || "Standalone unit")} · ${escapeHtml(unit.unit_type)}</span>
      </label>
    `).join("") || `<p class="re-muted">Add units to this property before applying expenses.</p>`;
  }

  function openExpenseDetails(expenseId) {
    const expense = state.expenses.find(item => item.id === expenseId);
    if (!expense) return;
    state.selectedExpense = expense;
    const archived = state.currentPropertyDetail?.status === "archived";
    root.querySelector('[data-action="edit-expense"]').hidden = archived || !canProperty("finance.edit");
    root.querySelector('[data-action="save-expense-allocation"]').hidden = archived || !canProperty("finance.edit");
    state.expenseSelectedUnitIds = [...(expense.unit_ids || [])];
    $("reExpenseDetailsTitle").textContent = `${expense.category} expense`;
    els.expenseDetailsBody.innerHTML = `
      <div class="re-dl">
        ${dlRow("Recorded expense worth", money(expense.amount))}
        ${dlRow("Lease billing", expense.allocation_basis === "split" ? "Split across affected active leases" : "Set amount per affected active lease")}
        ${expense.allocation_basis === "per_lease" ? dlRow("Amount per lease", money(expense.lease_charge_amount ?? expense.amount)) : ""}
        ${dlRow("Affected active leases", Number(expense.active_lease_count || 0))}
        ${Number.isFinite(Number(expense.projected_recovery)) ? dlRow("Estimated current rent recovery", money(expense.projected_recovery)) : ""}
        ${Number(expense.projected_income) > 0 ? dlRow("Estimated surplus income", money(expense.projected_income)) : ""}
        ${dlRow("Frequency", expense.frequency || "One-time")}
        ${dlRow("Supplier", expense.supplier)}
        ${dlRow("Date", expense.date)}
        ${dlRow("Applied to units", expenseAllocationLabel(expense))}
        ${dlRow("Notes", expense.notes)}
      </div>
    `;
    els.expenseAllocationMode.value = expense.allocation_mode || "none";
    renderExpenseUnitSelection();
    showOverlayAndModal(els.expenseDetailsOverlay, els.expenseDetailsModal);
  }

  function closeExpenseDetails() {
    hideOverlayAndModal(els.expenseDetailsOverlay, els.expenseDetailsModal,
      els.expensesList.querySelector(`[data-expense-id="${state.selectedExpense?.id || ""}"]`));
    state.selectedExpense = null;
    state.expenseSelectedUnitIds = [];
  }

  function onExpenseAllocationModeChange() {
    state.expenseSelectedUnitIds = [
      ...els.expenseUnitSelection.querySelectorAll('input[type="checkbox"]:checked'),
    ].map(input => input.value);
    renderExpenseUnitSelection();
  }

  function openExpenseForm(expense = null) {
    els.expenseForm.reset();
    $("reExpenseFormId").value = expense?.id || "";
    $("reExpenseFormTitle").textContent = expense ? "Edit expense" : "Add expense";
    $("reExpenseCategory").value = expense?.category || "";
    $("reExpenseAmount").value = expense?.amount ?? "";
    $("reExpenseAllocationBasis").value = expense?.allocation_basis || "split";
    $("reExpenseLeaseChargeAmount").value = expense?.lease_charge_amount ?? expense?.amount ?? "";
    syncExpenseAllocationFields();
    $("reExpenseSupplier").value = expense?.supplier || "";
    $("reExpenseFrequency").value = expense?.frequency || "One-time";
    $("reExpenseNotes").value = expense?.notes || "";
    $("reExpenseSubmit").textContent = expense ? "Save changes" : "Save expense";
    hideOverlayAndModal(els.expenseDetailsOverlay, els.expenseDetailsModal);
    showOverlayAndModal(els.expenseFormOverlay, els.expenseFormModal);
  }

  // ---------- Utilities tab ----------
  async function loadUtilitiesPanel() {
    try {
      const utilities = await apiGet(`/properties/${state.currentPropertyId}/utilities`);
      if (!utilities.length) {
        els.utilitiesList.innerHTML = `<p class="re-muted">No utility meters recorded.</p>`;
        return;
      }
      els.utilitiesList.innerHTML = utilities.map(u => `
        <div class="re-row">
          <div class="re-row-main">
            <div class="re-row-title">${escapeHtml(u.utility_type)} — ${escapeHtml(u.meter_number)}</div>
            <div class="re-row-meta">Reading ${escapeHtml(u.reading_date)}: ${u.previous_reading} → ${u.current_reading}</div>
          </div>
          <div class="re-row-side"><div class="amt">${money((u.current_reading - u.previous_reading) * u.rate)}</div></div>
        </div>
      `).join("");
    } catch (err) {
      els.utilitiesList.innerHTML = `<p class="re-muted">Unable to load utilities.</p>`;
    }
  }

  // ---------------------------------------------------------------------
  // TABS
  // ---------------------------------------------------------------------
  const TAB_LOADERS = {
    tenants: loadTenantsPanel,
    leases: loadLeasesPanel,
    maintenance: loadMaintenancePanel,
    expenses: loadExpensesPanel,
    utilities: loadUtilitiesPanel,
  };

  function switchTab(tabName) {
    state.activeTab = tabName;
    els.tabs.forEach(t => {
      const active = t.dataset.tab === tabName;
      t.classList.toggle("active", active);
      t.setAttribute("aria-selected", String(active));
    });
    els.panels.forEach(p => p.classList.toggle("active", p.dataset.panel === tabName));
    if (TAB_LOADERS[tabName]) TAB_LOADERS[tabName]();
  }

  // ---------------------------------------------------------------------
  // ADD / EDIT PROPERTY MODAL
  // ---------------------------------------------------------------------
  function openAddPropertyForm() {
    state.propertyFormMode = "add";
    els.propFormTitle.textContent = "Add property";
    els.propForm.reset();
    $("rePropFormId").value = "";
    $("rePropertyLocationButton").dataset.location = "";
    $("rePropertyLocationButton").dataset.latitude = "";
    $("rePropertyLocationButton").dataset.longitude = "";
    $("rePropertyLocationButton").querySelector(".location_text").textContent = "Choose location on map";
    showMainContentModal(els.propFormOverlay, els.propFormModal);
  }

  function openEditPropertyForm() {
    const p = state.currentPropertyDetail;
    if (!p) return;
    state.propertyFormMode = "edit";
    els.propFormTitle.textContent = "Edit property";
    $("rePropFormId").value = p.id;
    $("rePropFormName").value = p.name || "";
    $("rePropFormType").value = p.type || "";
    $("rePropFormAddress").value = p.address || "";
    $("rePropFormLat").value = p.latitude ?? "";
    $("rePropFormLng").value = p.longitude ?? "";
    $("rePropFormDescription").value = p.description || "";
    const locationButton = $("rePropertyLocationButton");
    locationButton.dataset.location = p.address || "";
    locationButton.dataset.latitude = p.latitude ?? "";
    locationButton.dataset.longitude = p.longitude ?? "";
    locationButton.querySelector(".location_text").textContent = p.address || "Choose location on map";
    showMainContentModal(els.propFormOverlay, els.propFormModal);
  }

  function closePropertyForm() {
    hideMainContentModal(els.propFormOverlay, els.propFormModal,
      root.querySelector('[data-action="open-add-property"], [data-action="edit-property"]'));
  }

  async function onPropertyFormSubmit(e) {
    e.preventDefault();
    const locationButton = $("rePropertyLocationButton");
    if (!locationButton.dataset.location) {
      showToast("Choose the property location on the map first.", "error");
      return;
    }
    $("rePropFormAddress").value = locationButton.dataset.location;
    $("rePropFormLat").value = locationButton.dataset.latitude || "";
    $("rePropFormLng").value = locationButton.dataset.longitude || "";
    const payload = {
      name: $("rePropFormName").value.trim(),
      type: $("rePropFormType").value,
      address: $("rePropFormAddress").value.trim(),
      latitude: $("rePropFormLat").value !== "" ? Number($("rePropFormLat").value) : null,
      longitude: $("rePropFormLng").value !== "" ? Number($("rePropFormLng").value) : null,
      description: $("rePropFormDescription").value.trim() || null,
    };
    const submitBtn = $("rePropFormSubmitBtn");
    submitBtn.disabled = true;
    const original = submitBtn.textContent;
    submitBtn.textContent = "Saving…";
    try {
      if (state.propertyFormMode === "add") {
        const createdProperty = await apiSend("/properties", "POST", payload);
        showToast("Property added. Set its policies before assigning tenants.", "success");
        closePropertyForm();
        await loadProperties();
        if (createdProperty?.id) await openProperty(createdProperty.id);
      } else {
        const id = $("rePropFormId").value;
        await apiSend(`/properties/${id}`, "PUT", payload);
        showToast("Property updated.", "success");
        closePropertyForm();
        await loadPropertyWorkspace(id);
      }
    } catch (err) {
      showToast(err.message || "Unable to save property.", "error");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = original;
    }
  }

  async function onPropertyImageInputChange() {
    const files = [...els.propertyImageInput.files];
    const propertyId = state.propertyActionId;
    els.propertyImageInput.value = "";
    if (!propertyId || !files.length) return;
    try {
      await apiUpload(`/properties/${propertyId}/images`, files);
      showToast("Property photos uploaded. The first photo is the default viewing image.", "success");
      await loadProperties();
    } catch (err) {
      showToast(err.message || "Unable to upload property photos.", "error");
    }
  }

  async function onPropertyGridActionClick(event) {
    const action = event.target.closest("[data-action]");
    if (!action) return;
    event.stopPropagation();

    if (action.dataset.action === "property-menu") {
      const card = action.closest(".re-property-card");
      const menu = card.querySelector(".re-property-menu");
      const isOpen = !menu.hidden;
      root.querySelectorAll(".re-property-menu").forEach(item => { item.hidden = true; });
      root.querySelectorAll(".re-property-menu-trigger").forEach(item => item.setAttribute("aria-expanded", "false"));
      menu.hidden = isOpen;
      action.setAttribute("aria-expanded", String(!isOpen));
      return;
    }

    const propertyId = action.dataset.propertyId;
    if (action.dataset.action === "upload-property-images") {
      state.propertyActionId = propertyId;
      els.propertyImageInput.click();
    } else if (action.dataset.action === "set-viewing-image") {
      try {
        await apiSend(`/properties/${propertyId}/viewing-image`, "PUT", { image_id: action.dataset.imageId });
        showToast("Customer-app viewing image updated.", "success");
        await loadProperties();
      } catch (err) {
        showToast(err.message || "Unable to change viewing image.", "error");
      }
    } else if (action.dataset.action === "delete-property") {
      if (!window.confirm("Archive this property? Its buildings, units, leases, payments, expenses and photos will remain available for recovery.")) return;
      try {
        const result = await apiSend(`/properties/${propertyId}`, "DELETE");
        window.RealEstateLifecycle.emit("property.archived", result.property);
        showHookWarnings(result.hook_errors);
        showToast("Property archived. You can recover it from Archived properties.", "success");
        await loadProperties();
      } catch (err) {
        showToast(err.message || "Unable to archive property.", "error");
      }
    } else if (action.dataset.action === "restore-property") {
      try {
        const result = await apiSend(`/properties/${propertyId}/restore`, "POST");
        window.RealEstateLifecycle.emit("property.restored", result.property);
        showHookWarnings(result.hook_errors);
        showToast("Property and its records restored.", "success");
        await loadProperties();
      } catch (err) {
        showToast(err.message || "Unable to restore property.", "error");
      }
    } else if (action.dataset.action === "permanently-delete-property") {
      if (!window.confirm("Permanently delete this archived property and all its buildings, units, tenants without other leases, leases, payments, expenses, maintenance, utilities and uploaded photos? This cannot be undone.")) return;
      try {
        const result = await apiSend(`/properties/${propertyId}/permanent`, "DELETE");
        window.RealEstateLifecycle.emit("property.permanently_deleted", result);
        showHookWarnings(result.hook_errors);
        if (result.image_cleanup_errors?.length) {
          showToast("Property deleted; some uploaded photos could not be removed. See server logs.", "error");
        } else {
          showToast("Property and its contained records permanently deleted.", "success");
        }
        await loadProperties();
      } catch (err) {
        showToast(err.message || "Unable to permanently delete property.", "error");
      }
    }
  }

  function showHookWarnings(errors) {
    if (errors?.length) {
      showToast("The action completed, but one or more registered lifecycle hooks failed. Check server logs.", "error");
    }
  }

  // ---------------------------------------------------------------------
  // ADD BUILDING MODAL
  // ---------------------------------------------------------------------
  function openAddBuildingForm() {
    els.buildingForm.reset();
    $("reBuildingFormUnitsPerFloor").value = 4;
    $("reBuildingFormType").value = "1 Bedroom";
    showMainContentModal(els.buildingFormOverlay, els.buildingFormModal, root.querySelector('[data-action="add-building"]'));
  }
  function closeBuildingForm() {
    hideMainContentModal(els.buildingFormOverlay, els.buildingFormModal, root.querySelector('[data-action="add-building"]'));
  }
  async function onBuildingFormSubmit(e) {
    e.preventDefault();
    const name = $("reBuildingFormName").value.trim();
    const floors = Number($("reBuildingFormFloors").value) || 1;
    const files = [...$("reBuildingFormImages").files];
    try {
      const result = await apiSend(`/properties/${state.currentPropertyId}/buildings`, "POST", {
        name,
        floors,
        units_per_floor: Number($("reBuildingFormUnitsPerFloor").value) || 1,
        unit_type: $("reBuildingFormType").value,
        rent: $("reBuildingFormRent").value ? Number($("reBuildingFormRent").value) : undefined,
        prefix: $("reBuildingFormPrefix").value.trim() || undefined,
      });
      $("reBuildingFormImages").value = "";
      closeBuildingForm();
      state.unitFilters.building_id = result.building.id;
      state.expandedBuildingId = result.building.id;
      await loadPropertyWorkspace(state.currentPropertyId);
      switchTab("units");
      if (files.length) {
        try {
          await Promise.all(result.units.map(unit => apiUpload(`/units/${unit.id}/images`, files)));
        } catch (err) {
          showToast(`Category created; some photos could not be uploaded: ${err.message}`, "error");
          return;
        }
      }
      showToast(`Category created with ${result.units.length} units.`, "success");
    } catch (err) {
      showToast(err.message || "Unable to add category.", "error");
    }
  }

  // ---------------------------------------------------------------------
  // ADD UNITS MODAL (with unit-number generation)
  // ---------------------------------------------------------------------
  function openAddUnitsForm(mode = "generate", buildingId = null) {
    state.unitFormMode = mode;
    $("reUnitFormTitle").textContent = mode === "manual" ? "Add unit manually" : "Generate similar units";
    els.suggestedNumbers.innerHTML = "";
    state.generatedUnitNumbers = [];
    $("reGenFloors").value = 1;
    $("reGenPerFloor").value = 4;
    $("reGenPrefix").value = "";
    $("reUnitFormRent").value = "";
    $("reManualUnitNumber").value = "";
    $("reManualUnitFloor").value = 1;
    $("reManualUnitRent").value = "";
    $("reManualUnitBedrooms").value = "";
    $("reManualUnitBathrooms").value = 1;
    $("reManualUnitType").value = "1 Bedroom";
    $("reManualUnitImages").value = "";
    $("reGeneratedUnitImages").value = "";
    $("reManualUnitFields").hidden = mode !== "manual";
    $("reUnitBuildingFields").hidden = mode === "manual";
    $("reUnitGenerationFields").hidden = mode === "manual";
    $("reGeneratedUnitDetails").hidden = mode === "manual";
    $("reGeneratedUnitImageField").hidden = mode === "manual";
    els.unitFormModal.setAttribute("aria-label", mode === "manual" ? "Add unit manually" : "Generate similar units");
    root.querySelector('[data-action="save-units"]').hidden = mode === "manual";
    root.querySelector('[data-action="save-manual-unit"]').hidden = mode !== "manual";
    if (buildingId) $("reUnitFormBuilding").value = buildingId;
    else if (state.unitFilters.building_id) $("reUnitFormBuilding").value = state.unitFilters.building_id;
    showMainContentModal(els.unitFormOverlay, els.unitFormModal, root.querySelector('[data-action="add-unit"]'));
  }
  function closeUnitsForm() {
    hideMainContentModal(els.unitFormOverlay, els.unitFormModal, root.querySelector('[data-action="add-unit"]'));
  }

  async function onGenerateUnitNumbers() {
    const buildingId = $("reUnitFormBuilding").value;
    if (!buildingId) { showToast("Choose a building first.", "error"); return; }
    try {
      const numbers = await apiSend(`/buildings/${buildingId}/units/generate-numbers`, "POST", {
        floors: Number($("reGenFloors").value) || 1,
        units_per_floor: Number($("reGenPerFloor").value) || 1,
        prefix: $("reGenPrefix").value.trim() || undefined,
      });
      renderSuggestedNumbers(numbers);
    } catch (err) {
      showToast(err.message || "Unable to generate unit numbers.", "error");
    }
  }

  function renderSuggestedNumbers(numbers) {
    els.suggestedNumbers.innerHTML = numbers.map((n, idx) =>
      `<input type="text" value="${escapeHtml(n)}" data-index="${idx}" aria-label="Unit number ${idx + 1}">`
    ).join("");
  }

  async function onSaveGeneratedUnits() {
    const buildingId = $("reUnitFormBuilding").value;
    const unitType = $("reUnitFormType").value;
    const rentInput = $("reUnitFormRent").value;
    const imageFiles = [...$("reGeneratedUnitImages").files];
    const numberInputs = [...els.suggestedNumbers.querySelectorAll("input")];
    if (!buildingId) { showToast("Choose a building first.", "error"); return; }
    if (!numberInputs.length) { showToast("Generate unit numbers first.", "error"); return; }

    const units = numberInputs.map((inp, idx) => ({
      unit_number: inp.value.trim(),
      unit_type: unitType,
      floor: Math.floor(idx / (Number($("reGenPerFloor").value) || 1)) + 1,
      rent: rentInput ? Number(rentInput) : undefined,
    })).filter(u => u.unit_number);

    if (!units.length) { showToast("Enter at least one unit number.", "error"); return; }

    try {
      const created = await apiSend(`/buildings/${buildingId}/units`, "POST", { units });
      $("reGeneratedUnitImages").value = "";
      closeUnitsForm();
      state.unitFilters.building_id = buildingId;
      state.expandedBuildingId = buildingId;
      await loadPropertyWorkspace(state.currentPropertyId);
      switchTab("units");
      if (imageFiles.length) {
        try {
          await Promise.all(created.map(unit => apiUpload(`/units/${unit.id}/images`, imageFiles)));
        } catch (err) {
          showToast(`Units were added; some photos could not be uploaded: ${err.message}`, "error");
          return;
        }
      }
      showToast(`${created.length} unit(s) added.`, "success");
    } catch (err) {
      showToast(err.message || "Unable to save units.", "error");
    }
  }

  async function onSaveManualUnit() {
    const buildingId = state.unitFormMode === "manual" ? "" : $("reUnitFormBuilding").value;
    const unitType = $("reManualUnitType").value;
    const files = [...$("reManualUnitImages").files];
    const unit = {
      unit_number: $("reManualUnitNumber").value.trim(),
      floor: Number($("reManualUnitFloor").value) || 1,
      unit_type: unitType,
      rent: $("reManualUnitRent").value ? Number($("reManualUnitRent").value) : undefined,
      bedrooms: Number($("reManualUnitBedrooms").value) || 0,
      bathrooms: Number($("reManualUnitBathrooms").value) || 1,
    };
    if (!unit.unit_number) {
      showToast("Enter a unit number.", "error");
      return;
    }
    try {
      const endpoint = buildingId
        ? `/buildings/${buildingId}/units`
        : `/properties/${state.currentPropertyId}/units`;
      const createdUnits = await apiSend(endpoint, "POST", unit);
      const created = createdUnits[0];
      if (!created) throw new Error("The unit was not created.");
      closeUnitsForm();
      state.unitFilters.building_id = buildingId || "";
      state.expandedBuildingId = buildingId || null;
      await loadPropertyWorkspace(state.currentPropertyId);
      switchTab("units");
      if (files.length) {
        try {
          await apiUpload(`/units/${created.id}/images`, files);
        } catch (err) {
          showToast(`Unit was added; its photos could not be uploaded: ${err.message}`, "error");
          return;
        }
      }
      showToast("Unit added.", "success");
    } catch (err) {
      showToast(err.message || "Unable to add unit.", "error");
    }
  }

  // ---------------------------------------------------------------------
  // UNIT DETAIL DRAWER
  // ---------------------------------------------------------------------
  async function openUnitDrawer(unitId) {
    state.selectedUnitId = unitId;
    showOverlayAndModal(els.unitDrawerOverlay, els.unitDrawer);
    els.unitDrawerBody.innerHTML = `<div class="re-skeleton" style="width:60%;margin-bottom:10px;"></div><div class="re-skeleton" style="width:90%;"></div>`;
    try {
      const u = await apiGet(`/units/${unitId}`);
      renderUnitDrawer(u);
    } catch (err) {
      els.unitDrawerBody.innerHTML = `<p class="re-muted">Unable to load this unit.</p>`;
    }
  }

  function renderUnitDrawer(u) {
    state.currentUnitDetail = u;
    els.unitDrawerTitle.textContent = u.unit_number;
    els.unitDrawerSub.textContent = `${u.unit_type} · ${u.building_name} · Floor ${u.floor}`;

    const occupied = !!u.current_lease;
    const propertyArchived = state.currentPropertyDetail?.status === "archived";
    root.querySelector('[data-action="edit-unit"]').hidden = propertyArchived || !canProperty("property.units.manage");
    root.querySelector('[data-action="delete-unit"]').hidden = propertyArchived || !u.can_manage || !canProperty("property.units.manage");
    els.assignTenantBtn.hidden = occupied || propertyArchived || !canProperty("property.leases.create");
    els.terminateLeaseBtn.hidden = !occupied || propertyArchived || !canProperty("property.leases.terminate");

    let leaseSection = "";
    if (u.current_lease) {
      leaseSection = `
        <div class="re-section">
          <h3 class="re-section-title">Current lease</h3>
          <div class="re-dl">
            ${dlRow("Tenant", u.current_tenant_name)}
            ${dlRow("Start date", u.current_lease.start_date)}
            ${dlRow("End date", u.current_lease.end_date)}
            ${dlRow("Rent", money(u.current_lease.rent))}
            ${dlRow("Outstanding balance", money(u.outstanding_balance))}
            ${dlRow("Status", humanizeStatus(u.current_lease.status))}
          </div>
        </div>`;
    }

    const paymentsSection = u.payments && u.payments.length ? `
      <div class="re-section">
        <h3 class="re-section-title">Recent payments</h3>
        ${u.payments.map(p => `
          <div class="re-row" style="cursor:default;">
            <div class="re-row-main">
              <div class="re-row-title">${escapeHtml(p.period)}</div>
              <div class="re-row-meta">${escapeHtml(p.method)} · ${escapeHtml(p.date)}</div>
            </div>
            <div class="re-row-side"><div class="amt">${money(p.amount)}</div></div>
          </div>
        `).join("")}
      </div>` : "";

    const maintenanceSection = u.maintenance && u.maintenance.length ? `
      <div class="re-section">
        <h3 class="re-section-title">Maintenance</h3>
        ${u.maintenance.map(m => `
          <div class="re-row" style="cursor:default;">
            <div class="re-row-main">
              <div class="re-row-title">${escapeHtml(m.issue)} <span class="re-badge ${statusBadgeClass(m.status)}">${humanizeStatus(m.status)}</span></div>
              <div class="re-row-meta">${escapeHtml(m.priority)} priority · ${escapeHtml(m.reported_date)}</div>
            </div>
          </div>
        `).join("")}
      </div>` : "";

    els.unitDrawerBody.innerHTML = `
      <div class="re-section">
        <h3 class="re-section-title">Overview</h3>
        <div class="re-dl">
          ${dlRow("Unit number", u.unit_number)}
          ${dlRow("Type", u.unit_type)}
          ${dlRow("Bedrooms / Bathrooms", `${u.bedrooms} / ${u.bathrooms}`)}
          ${dlRow("Size", u.size_sqm ? `${u.size_sqm} sqm` : "—")}
          ${dlRow("Status", humanizeStatus(u.status))}
        </div>
      </div>
      ${u.images && u.images.length ? `
        <div class="re-section">
          <h3 class="re-section-title">Unit photos</h3>
          <div class="re-image-gallery">${u.images.map(url => `<img src="${escapeHtml(url)}" alt="Unit ${escapeHtml(u.unit_number)}" loading="lazy" decoding="async" fetchpriority="low">`).join("")}</div>
        </div>` : ""}
      <div class="re-section">
        <h3 class="re-section-title">Financial</h3>
        <div class="re-dl">
          ${dlRow("Rent", money(u.rent))}
          ${dlRow("Applied recurring expenses", money(u.expense_total_monthly || 0))}
          ${dlRow("Rent incl. allocated expenses", money(u.effective_rent ?? u.rent))}
          ${dlRow("Deposit", money(u.deposit))}
          ${dlRow("Service charge", money(u.service_charge))}
          ${dlRow("Payment frequency", u.payment_frequency)}
          ${dlRow("Payment due day", u.payment_due_day)}
        </div>
      </div>
      ${leaseSection}
      ${u.included_expenses && u.included_expenses.length ? `
        <div class="re-section">
          <h3 class="re-section-title">Expenses applied to this unit</h3>
          ${u.included_expenses.map(expense => `
            <div class="re-row re-unit-expense-row">
              <div class="re-row-main">
                <div class="re-row-title">${escapeHtml(expense.category)}</div>
                <div class="re-row-meta">${escapeHtml(expense.frequency)}</div>
              </div>
              <div class="re-row-side"><div class="amt">${money(expense.amount)}</div></div>
            </div>
          `).join("")}
        </div>` : ""}
      ${paymentsSection}
      ${maintenanceSection}
    `;
  }

  function editSelectedUnit() {
    const unit = state.currentUnitDetail;
    if (!unit) return;
    const typeOptions = (state.meta?.unit_types || []).map(type =>
      `<option value="${escapeHtml(type)}" ${type === unit.unit_type ? "selected" : ""}>${escapeHtml(type)}</option>`
    ).join("");
    els.unitDrawerBody.innerHTML = `
      <form id="reEditUnitForm">
        <label class="re-field"><span>Unit number *</span><input name="unit_number" required value="${escapeHtml(unit.unit_number)}"></label>
        <div class="re-field-row">
          <label class="re-field"><span>Floor</span><input name="floor" type="number" min="1" value="${unit.floor || 1}"></label>
          <label class="re-field"><span>Unit type *</span><select name="unit_type" required>${typeOptions}</select></label>
        </div>
        <div class="re-field-row">
          <label class="re-field"><span>Bedrooms</span><input name="bedrooms" type="number" min="0" value="${unit.bedrooms ?? 0}"></label>
          <label class="re-field"><span>Bathrooms</span><input name="bathrooms" type="number" min="0" value="${unit.bathrooms ?? 1}"></label>
        </div>
        <div class="re-field-row">
          <label class="re-field"><span>Monthly rent (KES)</span><input name="rent" type="number" min="0" value="${unit.rent ?? 0}"></label>
          <label class="re-field"><span>Size (sqm)</span><input name="size_sqm" type="number" min="0" step="any" value="${unit.size_sqm ?? ""}"></label>
        </div>
        <label class="re-field"><span>Status</span><select name="status">${(state.meta?.unit_statuses || []).map(status => `<option value="${status}" ${status === unit.status ? "selected" : ""}>${humanizeStatus(status)}</option>`).join("")}</select></label>
        <label class="re-field"><span>Add unit photos</span><input name="images" type="file" accept="image/jpeg,image/png,image/webp" multiple></label>
        <button type="submit" class="re-btn re-btn-primary">Save unit</button>
      </form>
    `;
    $("reEditUnitForm").addEventListener("submit", saveEditedUnit);
  }

  async function saveEditedUnit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const formData = new FormData(form);
    const payload = {
      unit_number: String(formData.get("unit_number")).trim(),
      floor: Number(formData.get("floor")) || 1,
      unit_type: formData.get("unit_type"),
      bedrooms: Number(formData.get("bedrooms")) || 0,
      bathrooms: Number(formData.get("bathrooms")) || 0,
      rent: Number(formData.get("rent")) || 0,
      size_sqm: formData.get("size_sqm") ? Number(formData.get("size_sqm")) : null,
      status: formData.get("status"),
    };
    const files = [...form.querySelector('[name="images"]').files];
    try {
      await apiSend(`/units/${state.selectedUnitId}`, "PUT", payload);
      if (files.length) await apiUpload(`/units/${state.selectedUnitId}/images`, files);
      showToast("Unit updated.", "success");
      await loadPropertyWorkspace(state.currentPropertyId);
      await openUnitDrawer(state.selectedUnitId);
      if (state.activeTab === "units") renderUnitsGrid();
    } catch (err) {
      showToast(err.message || "Unable to update unit.", "error");
    }
  }

  async function deleteSelectedUnit() {
    const unit = state.currentUnitDetail;
    if (!unit || !unit.can_manage) return;
    const message = `Permanently delete unit ${unit.unit_number}? Units with lease, expense, maintenance, utility or customer request history cannot be deleted.`;
    if (!window.confirm(message)) return;

    try {
      const result = await apiSend(`/units/${encodeURIComponent(unit.id)}`, "DELETE");
      showToast(result.image_cleanup_errors?.length
        ? "Unit deleted, but one or more uploaded photos could not be removed."
        : "Unit deleted.", result.image_cleanup_errors?.length ? "error" : "success");
      closeUnitDrawer();
      await loadPropertyWorkspace(state.currentPropertyId);
    } catch (err) {
      showToast(err.message || "Unable to delete unit.", "error");
    }
  }

  function closeUnitDrawer() {
    const trigger = state.selectedUnitId
      ? root.querySelector(`.re-unit-card[data-unit-id="${state.selectedUnitId}"]`)
      : null;
    hideOverlayAndModal(els.unitDrawerOverlay, els.unitDrawer, trigger);
    state.selectedUnitId = null;
    state.currentUnitDetail = null;
  }

  async function onTerminateLease() {
    const unitId = state.selectedUnitId;
    if (!unitId) return;
    try {
      const unit = await apiGet(`/units/${unitId}`);
      if (!unit.current_lease) return;
      const result = await apiSend(`/leases/${unit.current_lease.id}/terminate`, "POST");
      window.RealEstateLifecycle.emit("lease.terminated", result);
      showHookWarnings(result.hook_errors);
      showToast(result.tenant?.status === "archived"
        ? "Lease terminated; tenant archived. Unit is now vacant."
        : "Lease terminated. Unit is now vacant.", "success");
      openUnitDrawer(unitId);
      await loadPropertyWorkspace(state.currentPropertyId);
      if (state.activeTab === "units") loadUnitsPanel();
    } catch (err) {
      showToast(err.message || "Unable to terminate lease.", "error");
    }
  }

  // ---------------------------------------------------------------------
  // PROPERTY-LEVEL LEASE AND PAYMENT POLICIES
  // ---------------------------------------------------------------------
  function openPropertyPolicies(required) {
    if (!state.currentPropertyId || !state.propertyPolicies || !canProperty("property.properties.edit")) return;
    state.policySetupRequired = Boolean(required);
    const configuration = state.propertyPolicies.configuration || {};
    const deposit = configuration.deposit || {};
    const firstMonth = configuration.mid_month_rent || {};
    const firstRent = configuration.first_month_rent || {};
    const schedule = configuration.rent_schedule || {};
    const late = configuration.late_payment || {};
    const paymentRules = configuration.payment_rules || {};
    const leaseTerms = configuration.lease_terms || {};
    const vacating = configuration.vacating || {};
    const maintenance = configuration.maintenance || {};
    const occupancy = configuration.occupancy || {};
    const arrears = configuration.arrears || {};
    const stk = configuration.stk_push || {};
    const stkCredentials = state.propertyPolicies?.stk_credentials || {};
    const methods = configuration.manual_methods || [];

    const depositMode = $("rePolicyDepositMode");
    depositMode.querySelector("[data-legacy-deposit-option]")?.remove();
    const legacyNotice = $("rePolicyDepositLegacyNotice");
    if (deposit.mode === "rent_multiple") {
      const legacyOption = document.createElement("option");
      legacyOption.value = "";
      legacyOption.textContent = "Choose a replacement for the saved rent-multiple rule";
      legacyOption.dataset.legacyDepositOption = "true";
      depositMode.prepend(legacyOption);
      depositMode.value = "";
      legacyNotice.hidden = false;
    } else {
      depositMode.value = deposit.mode || "none";
      legacyNotice.hidden = true;
    }
    $("rePolicyDepositFixed").value = deposit.fixed_amount ?? 0;
    $("rePolicyDepositPercentage").value = deposit.percentage ?? 100;
    $("rePolicyDepositTiming").value = deposit.due_timing || "before_occupation";
    $("rePolicyDepositDeadline").value = deposit.deadline_days || 7;
    $("rePolicyDepositRefundDays").value = deposit.refund_within_days ?? 14;
    $("rePolicyFirstRentTiming").value = firstRent.due_timing || "before_occupation";
    $("rePolicyFirstRentDeadline").value = firstRent.deadline_days || 7;
    $("rePolicyRequireMoveInPayment").checked = Boolean(firstRent.required_before_occupation);
    $("rePolicyFirstMonthMode").value = firstMonth.mode === "prorated_calendar_days"
      ? "prorated_30_day"
      : firstMonth.mode || "prorated_30_day";
    $("rePolicyFirstMonthFixed").value = firstMonth.fixed_amount ?? 0;
    $("rePolicyNormalRentStart").value = firstMonth.normal_rent_starts || "next_period";
    $("rePolicyFrequency").value = "Monthly";
    $("rePolicyDueDay").value = schedule.due_day ?? 5;
    $("rePolicyDueWeekday").value = schedule.due_weekday ?? 0;
    $("rePolicyDueMonth").value = schedule.due_month ?? 1;
    $("rePolicyGraceDays").value = schedule.grace_period_days ?? 5;
    $("rePolicyLateEnabled").checked = Boolean(late.enabled);
    $("rePolicyLateMode").value = late.penalty_mode || "fixed";
    $("rePolicyLateValue").value = late.penalty_value ?? 0;
    $("rePolicyLateMaximum").value = late.maximum_amount ?? 0;
    $("rePolicyPartialPayments").checked = paymentRules.partial_payments !== false;
    $("rePolicyOverpayments").checked = paymentRules.allow_overpayments !== false;
    $("rePolicyOverpaymentAction").value = paymentRules.overpayment_action || "carry";
    $("rePolicyTerminationNotice").value = leaseTerms.termination_notice_days ?? 30;
    $("rePolicyRenewalAllowed").checked = leaseTerms.renewal_allowed !== false;
    $("rePolicyVacatingNotice").value = vacating.notice_days ?? 30;
    $("rePolicyMaxOccupants").value = occupancy.maximum_occupants ?? "";
    $("rePolicySubletting").checked = Boolean(occupancy.subletting_allowed);
    $("rePolicyPropertyUse").value = occupancy.property_use || "as_agreed";
    $("rePolicyUseRestrictions").value = occupancy.use_restrictions || "";
    $("rePolicyArrearsDays").value = arrears.default_after_days ?? 30;
    $("rePolicyArrearsFollowUp").value = arrears.follow_up || "reminder_and_contact";
    $("rePolicyShowInApp").checked = configuration.mobile_app?.show_manual_payment_instructions !== false;
    $("rePolicyStkMessage").value = stk.message || "Hello {tenant_name}, pay KES {amount} for {property_name} / {unit_number}.";
    $("rePolicyStkEnvironment").value = stkCredentials.environment || "sandbox";
    $("rePolicyStkTransactionType").value = stkCredentials.transaction_type || "paybill";
    $("rePolicyStkShortcode").value = stkCredentials.shortcode || "";
    $("rePolicyStkConsumerKey").value = "";
    $("rePolicyStkConsumerSecret").value = "";
    $("rePolicyStkPasskey").value = "";
    $("rePolicyStkStatus").textContent = stkCredentials.configured
      ? `Daraja settings saved for this property (${stkCredentials.environment}, ${stkCredentials.transaction_type === "till" ? "Till" : "PayBill"}). Secret values stay hidden.`
      : "Set up this property's Daraja account to accept M-PESA prompts. Keys are encrypted before they are stored.";

    const listValues = {
      deposit_deductions: deposit.deductions || [],
      vacating_deductions: vacating.deductions || [],
      landlord_responsibilities: maintenance.landlord_responsibilities || [],
      tenant_responsibilities: maintenance.tenant_responsibilities || [],
    };
    root.querySelectorAll("[data-policy-list]").forEach(list => {
      const values = listValues[list.dataset.policyList] || [];
      list.querySelectorAll("[data-policy-option]").forEach(option => {
        option.checked = values.includes(option.dataset.policyOption);
      });
    });

    root.querySelectorAll("[data-policy-method]").forEach(card => {
      const method = methods.find(item => item.id === card.dataset.policyMethod) || {};
      const toggle = card.querySelector("[data-method-toggle]");
      toggle.checked = Boolean(method.enabled);
      card.querySelectorAll("[data-method-field]").forEach(field => {
        field.value = method[field.dataset.methodField] || "";
      });
      card.querySelector(".re-policy-method-fields").hidden = !toggle.checked;
    });
    root.querySelectorAll('input[name="rePolicyStkEnabled"]').forEach(radio => {
      const usable = Boolean(stk.enabled && stkCredentials.configured && stkCredentials.enabled);
      radio.checked = radio.value === String(usable);
    });
    els.policiesRequiredNotice.hidden = !state.policySetupRequired;
    root.querySelectorAll('[data-action="close-property-policies"]').forEach(button => {
      button.hidden = state.policySetupRequired;
    });
    els.breadcrumbs.inert = state.policySetupRequired;
    els.overviewView.inert = state.policySetupRequired;
    els.propertyView.inert = state.policySetupRequired;
    syncPolicyAmountFields();
    syncPolicyFrequencyFields();
    showMainContentModal(els.policiesOverlay, els.policiesModal, root.querySelector('[data-action="property-policies"]'));
  }

  function closePropertyPolicies() {
    if (state.policySetupRequired) return;
    if (!els.stkConfigModal.hidden) closeStkConfig();
    els.breadcrumbs.inert = false;
    els.overviewView.inert = false;
    els.propertyView.inert = false;
    hideMainContentModal(els.policiesOverlay, els.policiesModal,
      root.querySelector('[data-action="property-policies"]'));
  }

  function openStkConfig() {
    const enabledRadio = root.querySelector('input[name="rePolicyStkEnabled"][value="true"]');
    enabledRadio.checked = true;
    showOverlayAndModal(els.stkConfigOverlay, els.stkConfigModal,
      root.querySelector('[data-action="configure-stk-message"]'));
  }

  function closeStkConfig() {
    hideOverlayAndModal(els.stkConfigOverlay, els.stkConfigModal,
      root.querySelector('[data-action="configure-stk-message"]'));
  }

  function syncPolicyAmountFields() {
    const depositMode = $("rePolicyDepositMode").value;
    const depositEnabled = Boolean(depositMode && depositMode !== "none");
    $("rePolicyDepositFixedWrap").hidden = depositMode !== "fixed_amount";
    $("rePolicyDepositPercentageWrap").hidden = $("rePolicyDepositMode").value !== "percentage";
    $("rePolicyDepositFixed").disabled = !depositEnabled || depositMode !== "fixed_amount";
    $("rePolicyDepositPercentage").disabled = !depositEnabled || depositMode !== "percentage";
    $("rePolicyDepositTerms").disabled = !depositEnabled;
    $("rePolicyDepositDisabledNotice").hidden = depositEnabled;
    $("rePolicyFirstMonthFixedWrap").hidden = $("rePolicyFirstMonthMode").value !== "fixed_amount";
    $("rePolicyDepositDeadlineWrap").hidden = $("rePolicyDepositTiming").value !== "within_days";
    $("rePolicyFirstRentDeadlineWrap").hidden = $("rePolicyFirstRentTiming").value !== "within_days";
  }

  function syncPolicyFrequencyFields() {
    $("rePolicyFrequency").value = "Monthly";
    $("rePolicyDueDayWrap").hidden = false;
    $("rePolicyDueMonthWrap").hidden = true;
    $("rePolicyDueWeekdayWrap").hidden = true;
    $("rePolicyDueDay").disabled = false;
    $("rePolicyDueMonth").disabled = true;
    $("rePolicyDueWeekday").disabled = true;
    $("rePolicyDueDayLabel").textContent = "Due day of month";
    $("rePolicyDueHelp").textContent = "Rent is due monthly on the selected day.";
  }

  function onPolicyFormChange(event) {
    const toggle = event.target.closest("[data-method-toggle]");
    if (toggle) {
      const card = toggle.closest("[data-policy-method]");
      card.querySelector(".re-policy-method-fields").hidden = !toggle.checked;
      return;
    }
    if (["rePolicyDepositMode", "rePolicyFirstMonthMode", "rePolicyDepositTiming", "rePolicyFirstRentTiming"].includes(event.target.id)) {
      syncPolicyAmountFields();
    }
    if (event.target.id === "rePolicyDepositMode" && event.target.value) {
      event.target.querySelector("[data-legacy-deposit-option]")?.remove();
      $("rePolicyDepositLegacyNotice").hidden = true;
    }
    if (event.target.id === "rePolicyFrequency") syncPolicyFrequencyFields();
    if (event.target.matches('input[name="rePolicyStkEnabled"][value="true"]') && event.target.checked) {
      openStkConfig();
    }
  }

  function collectPropertyPolicyConfiguration() {
    const existing = state.propertyPolicies?.configuration || {};
    const depositMode = $("rePolicyDepositMode").value;
    const configuration = {
      version: 2,
      deposit: {
        mode: depositMode,
        fixed_amount: depositMode === "fixed_amount" ? Number($("rePolicyDepositFixed").value || 0) : 0,
        percentage: depositMode === "percentage" ? Number($("rePolicyDepositPercentage").value || 0) : 0,
        due_timing: depositMode === "none" ? "before_occupation" : $("rePolicyDepositTiming").value,
        deadline_days: depositMode === "none" ? 0 : Number($("rePolicyDepositDeadline").value || 0),
        refund_within_days: depositMode === "none" ? 14 : Number($("rePolicyDepositRefundDays").value || 0),
        deductions: [],
      },
      first_month_rent: {
        due_timing: $("rePolicyFirstRentTiming").value,
        deadline_days: Number($("rePolicyFirstRentDeadline").value || 0),
        required_before_occupation: $("rePolicyRequireMoveInPayment").checked,
      },
      mid_month_rent: {
        mode: $("rePolicyFirstMonthMode").value,
        fixed_amount: Number($("rePolicyFirstMonthFixed").value || 0),
        normal_rent_starts: $("rePolicyNormalRentStart").value,
      },
      rent_schedule: {
        frequency: $("rePolicyFrequency").value,
        due_day: Number($("rePolicyDueDay").value || 0),
        due_weekday: Number($("rePolicyDueWeekday").value || 0),
        due_month: Number($("rePolicyDueMonth").value || 0),
        grace_period_days: Number($("rePolicyGraceDays").value || 0),
      },
      rent_adjustment: existing.rent_adjustment || {
        enabled: false, adjustment_mode: "percentage", maximum_adjustment: 0,
        notice_period_days: 90, minimum_interval_months: 12,
      },
      late_payment: {
        enabled: $("rePolicyLateEnabled").checked,
        penalty_mode: $("rePolicyLateMode").value,
        penalty_value: Number($("rePolicyLateValue").value || 0),
        maximum_amount: Number($("rePolicyLateMaximum").value || 0),
      },
      // TODO: apply these payment limits to mobile M-PESA STK Push initiation and settlement.
      payment_rules: {
        partial_payments: $("rePolicyPartialPayments").checked,
        allow_overpayments: $("rePolicyOverpayments").checked,
        overpayment_action: $("rePolicyOverpaymentAction").value,
      },
      lease_terms: {
        duration_months: existing.lease_terms?.duration_months ?? null,
        renewal_allowed: $("rePolicyRenewalAllowed").checked,
        termination_notice_days: Number($("rePolicyTerminationNotice").value || 0),
      },
      vacating: {
        notice_days: Number($("rePolicyVacatingNotice").value || 0),
        inspection_required: existing.vacating?.inspection_required !== false,
        deposit_refund_days: depositMode === "none" ? 14 : Number($("rePolicyDepositRefundDays").value || 0),
        deductions: existing.vacating?.deductions || existing.deposit?.deductions || [],
      },
      maintenance: existing.maintenance || {
        landlord_responsibilities: ["structure", "major_systems", "common_areas"],
        tenant_responsibilities: ["cleanliness", "minor_damage", "prompt_reporting"],
      },
      occupancy: {
        maximum_occupants: $("rePolicyMaxOccupants").value ? Number($("rePolicyMaxOccupants").value) : null,
        subletting_allowed: $("rePolicySubletting").checked,
        property_use: $("rePolicyPropertyUse").value,
        use_restrictions: $("rePolicyUseRestrictions").value.trim(),
      },
      arrears: {
        default_after_days: Number($("rePolicyArrearsDays").value || 0),
        follow_up: $("rePolicyArrearsFollowUp").value,
      },
      stk_push: {
        enabled: root.querySelector('input[name="rePolicyStkEnabled"]:checked').value === "true",
        message: $("rePolicyStkMessage").value.trim(),
      },
      mobile_app: { show_manual_payment_instructions: $("rePolicyShowInApp").checked },
      manual_methods: [],
      extension: state.propertyPolicies?.configuration?.extension || {},
    };
    root.querySelectorAll("[data-policy-method]").forEach(card => {
      const method = { id: card.dataset.policyMethod, enabled: card.querySelector("[data-method-toggle]").checked };
      card.querySelectorAll("[data-method-field]").forEach(field => {
        method[field.dataset.methodField] = field.value.trim();
      });
      configuration.manual_methods.push(method);
    });
    root.querySelectorAll("[data-policy-list]").forEach(list => {
      const selected = [...list.querySelectorAll("[data-policy-option]:checked")]
        .map(option => option.dataset.policyOption);
      switch (list.dataset.policyList) {
        case "deposit_deductions": configuration.deposit.deductions = depositMode === "none" ? [] : selected; break;
        case "vacating_deductions": configuration.vacating.deductions = selected; break;
        case "landlord_responsibilities": configuration.maintenance.landlord_responsibilities = selected; break;
        case "tenant_responsibilities": configuration.maintenance.tenant_responsibilities = selected; break;
      }
    });
    return configuration;
  }

  function collectStkCredentials() {
    return {
      environment: $("rePolicyStkEnvironment").value,
      transaction_type: $("rePolicyStkTransactionType").value,
      shortcode: $("rePolicyStkShortcode").value.trim(),
      consumer_key: $("rePolicyStkConsumerKey").value.trim(),
      consumer_secret: $("rePolicyStkConsumerSecret").value.trim(),
      passkey: $("rePolicyStkPasskey").value.trim(),
    };
  }

  function stablePolicyString(value) {
    if (Array.isArray(value)) return `[${value.map(stablePolicyString).join(",")}]`;
    if (!value || typeof value !== "object") return JSON.stringify(value);
    return `{${Object.keys(value).sort().map(key => `${JSON.stringify(key)}:${stablePolicyString(value[key])}`).join(",")}}`;
  }

  async function onPropertyPoliciesSubmit(event) {
    event.preventDefault();
    if (!state.currentPropertyId) return;
    const submit = $("reSavePoliciesButton");
    submit.disabled = true;
    try {
      const configuration = collectPropertyPolicyConfiguration();
      const priorConfiguration = state.propertyPolicies?.configuration || {};
      const activeLeaseCount = Number(state.propertyPolicies?.active_lease_count || 0);
      const leaseTerms = { ...configuration };
      const priorLeaseTerms = { ...priorConfiguration };
      delete leaseTerms.stk_push;
      delete priorLeaseTerms.stk_push;
      const leaseTermsChanged = stablePolicyString(leaseTerms) !== stablePolicyString(priorLeaseTerms);
      let applyScope = "future_only";
      if (activeLeaseCount > 0 && leaseTermsChanged) {
        const applyToCurrent = window.confirm(
          `${activeLeaseCount} active ${activeLeaseCount === 1 ? "lease is" : "leases are"} attached to this property.\n\n` +
          "Choose OK to apply these policy changes to current and future leases. Choose Cancel to apply them only to future leases."
        );
        applyScope = applyToCurrent ? "current_and_future" : "future_only";
      }
      const result = await apiSend(
        `/properties/${state.currentPropertyId}/policies`,
        "PUT",
        { ...configuration, stk_credentials: collectStkCredentials(), apply_scope: applyScope }
      );
      state.propertyPolicies = result;
      $("rePolicyStkConsumerKey").value = "";
      $("rePolicyStkConsumerSecret").value = "";
      $("rePolicyStkPasskey").value = "";
      state.policySetupRequired = false;
      closePropertyPolicies();
      showToast(
        !leaseTermsChanged
          ? "Property policies and payment settings saved."
          : applyScope === "current_and_future"
          ? "Property policies saved and applied to active leases. Recorded payments and move-in charges were preserved."
          : "Property policies saved for future leases. Current leases keep their agreed terms.",
        "success"
      );
      refreshLeasePolicyPreview();
    } catch (err) {
      showToast(err.message || "Unable to save property policies.", "error");
    } finally {
      submit.disabled = false;
    }
  }

  function firstMonthRentAmount(rent, startDate, configuration) {
    const policy = configuration?.mid_month_rent || {};
    const mode = policy.mode || "prorated_30_day";
    const frequency = configuration?.rent_schedule?.frequency || "Monthly";
    const multipliers = { Daily: 12 / 365, Weekly: 12 / 52, Monthly: 1, Quarterly: 3, Annually: 12 };
    const periodRent = rent * (multipliers[frequency] || 1);
    if (policy.normal_rent_starts === "lease_start") return periodRent;
    if (["Daily", "Weekly"].includes(frequency)) {
      if (mode === "no_rent") return 0;
      if (mode === "fixed_amount") return Number(policy.fixed_amount) || 0;
      if (mode === "full_month") return periodRent;
      const parts = String(startDate || "").split("-").map(Number);
      if (parts.length !== 3 || !parts[0] || !parts[1] || !parts[2]) return periodRent;
      const day = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2])).getUTCDay();
      const daysRemaining = frequency === "Daily" ? 1 : 7 - ((day + 6) % 7);
      const dailyBase = mode === "prorated_30_day" ? rent / 30 : rent * 12 / 365;
      return Math.round((dailyBase * daysRemaining) * 100) / 100;
    }
    if (mode === "full_month") return rent;
    if (mode === "fixed_amount") return Number(policy.fixed_amount) || 0;
    if (mode === "no_rent") return 0;
    const parts = String(startDate || "").split("-").map(Number);
    if (parts.length !== 3 || !parts[0] || !parts[1] || !parts[2]) return rent;
    const lastDay = new Date(Date.UTC(parts[0], parts[1], 0)).getUTCDate();
    if (mode === "prorated_calendar_days") {
      return Math.round((rent * (lastDay - parts[2] + 1) / lastDay) * 100) / 100;
    }
    const days = Math.min(30, lastDay - parts[2] + 1);
    return Math.round((rent / 30 * Math.max(1, days)) * 100) / 100;
  }

  function refreshLeasePolicyPreview() {
    const preview = $("reLeasePolicyPreview");
    if (!preview || !state.propertyPolicies?.configuration) return;
    const config = state.propertyPolicies.configuration;
    const rent = Number($("reLeaseRent").value) || 0;
    const firstMonth = firstMonthRentAmount(rent, $("reLeaseStartDate").value, config);
    const rentMode = config.mid_month_rent?.mode || "prorated_30_day";
    const frequency = config.rent_schedule?.frequency || "Monthly";
    let rentRuleLabel = rentMode === "prorated_calendar_days"
      ? "prorated by actual calendar days" : "prorated using monthly rent ÷ 30";
    if (rentMode === "full_month") rentRuleLabel = "full monthly rent";
    else if (rentMode === "fixed_amount") rentRuleLabel = "fixed first-month amount";
    else if (rentMode === "no_rent") rentRuleLabel = "no first-month rent";
    else if (rentMode === "prorated_30_day") {
      const parts = String($("reLeaseStartDate").value || "").split("-").map(Number);
      if (parts.length === 3 && parts[0] && parts[1] && parts[2]) {
        const lastDay = new Date(Date.UTC(parts[0], parts[1], 0)).getUTCDate();
        rentRuleLabel = `prorated (${Math.min(30, lastDay - parts[2] + 1)} days × monthly rent ÷ 30)`;
      }
    } else if (rentMode === "prorated_calendar_days") {
      const parts = String($("reLeaseStartDate").value || "").split("-").map(Number);
      if (parts.length === 3 && parts[0] && parts[1] && parts[2]) {
        const lastDay = new Date(Date.UTC(parts[0], parts[1], 0)).getUTCDate();
        rentRuleLabel = `prorated (${lastDay - parts[2] + 1} of ${lastDay} calendar days)`;
      }
    }
    if (["Daily", "Weekly"].includes(frequency)) {
      rentRuleLabel = config.mid_month_rent?.normal_rent_starts === "lease_start"
        ? `normal ${frequency.toLowerCase()} rent starts immediately`
        : rentMode === "fixed_amount" ? "fixed first-period amount"
          : rentMode === "no_rent" ? "no first-period rent"
            : rentMode === "full_month" ? `full ${frequency.toLowerCase()} period`
              : `first ${frequency.toLowerCase()} period prorated by calendar days`;
    }
    const depositMode = config.deposit?.mode;
    const deposit = depositMode === "none" ? 0
      : depositMode === "fixed_amount" ? Number(config.deposit.fixed_amount) || 0
        : depositMode === "rent_multiple" ? rent * (Number(config.deposit.rent_multiple) || 0)
          : depositMode === "percentage" ? rent * (Number(config.deposit.percentage) || 0) / 100
            : rent;
    const depositRuleLabel = depositMode === "none" ? "no deposit"
      : depositMode === "fixed_amount" ? "fixed deposit"
        : depositMode === "rent_multiple" ? `${Number(config.deposit.rent_multiple) || 0} x monthly rent`
          : depositMode === "percentage" ? `${Number(config.deposit.percentage) || 0}% of monthly rent`
            : "one month of rent as deposit";
    const unit = state.units.find(item => item.id === state.selectedUnitId);
    const serviceCharge = Number(unit?.service_charge) || 0;
    const total = Math.round((firstMonth + deposit + serviceCharge) * 100) / 100;
    preview.innerHTML = `<strong>Due at move-in:</strong> ${escapeHtml(money(total))}<br><span>First-month rent (${escapeHtml(rentRuleLabel)}): ${escapeHtml(money(firstMonth))} · Deposit (${escapeHtml(depositRuleLabel)}): ${escapeHtml(money(deposit))}${serviceCharge ? ` · Service charge: ${escapeHtml(money(serviceCharge))}` : ""}</span>`;
    const requiredPayment = Boolean(
      config.first_month_rent?.required_before_occupation ||
      (Number(deposit) > 0 && config.deposit?.due_timing === "before_occupation") ||
      (Number(firstMonth) > 0 && config.first_month_rent?.due_timing === "before_occupation")
    );
    $("reLeaseMoveInPaymentFields").hidden = !requiredPayment;
    if (requiredPayment) $("reLeaseMoveInAmount").value = total.toFixed(2);
  }

  // ---------------------------------------------------------------------
  // ASSIGN TENANT / CREATE LEASE MODAL
  // ---------------------------------------------------------------------
  function openLeaseForm() {
    if (!state.propertyPolicies?.configured) {
      openPropertyPolicies(true);
      return;
    }
    els.leaseForm.reset();
    $("reLeaseStartDate").valueAsDate = new Date();
    $("reLeaseMoveInDate").value = state.meta?.today || new Date().toISOString().slice(0, 10);
    const policy = state.propertyPolicies?.configuration || {};
    const upfrontRequired = Boolean(
      policy.first_month_rent?.required_before_occupation ||
      (policy.deposit?.mode !== "none" && policy.deposit?.due_timing === "before_occupation") ||
      policy.first_month_rent?.due_timing === "before_occupation"
    );
    $("reLeaseMoveInPaymentFields").hidden = !upfrontRequired;
    const unit = state.units.find(u => u.id === state.selectedUnitId);
    if (unit) $("reLeaseRent").value = unit.rent;
    refreshLeasePolicyPreview();
    showMainContentModal(els.leaseFormOverlay, els.leaseFormModal, els.assignTenantBtn);
  }
  function closeLeaseForm() {
    hideMainContentModal(els.leaseFormOverlay, els.leaseFormModal, els.assignTenantBtn);
  }
  async function onLeaseFormSubmit(e) {
    e.preventDefault();
    const unitId = state.selectedUnitId;
    if (!unitId) return;
    const payload = {
      tenant_name: $("reLeaseTenantName").value.trim(),
      tenant_phone: $("reLeaseTenantPhone").value.trim(),
      tenant_email: $("reLeaseTenantEmail").value.trim() || null,
      start_date: $("reLeaseStartDate").value,
      rent: Number($("reLeaseRent").value),
      occupant_count: Number($("reLeaseOccupantCount").value || 1),
    };
    if (!$("reLeaseMoveInPaymentFields").hidden) {
      payload.move_in_payment = {
        amount: Number($("reLeaseMoveInAmount").value),
        method: $("reLeaseMoveInMethod").value,
        date: $("reLeaseMoveInDate").value,
        reference: $("reLeaseMoveInReference").value.trim() || null,
      };
    }
    try {
      const lease = await apiSend(`/units/${unitId}/lease`, "POST", payload);
      showToast(`Tenant assigned. ${money(lease.initial_total_due)} is due at move-in.`, "success");
      closeLeaseForm();
      openUnitDrawer(unitId);
      await loadPropertyWorkspace(state.currentPropertyId);
      if (state.activeTab === "units") loadUnitsPanel();
    } catch (err) {
      showToast(err.message || "Unable to create lease.", "error");
    }
  }

  // ---------------------------------------------------------------------
  // MAINTENANCE MODAL
  // ---------------------------------------------------------------------
  function openMaintenanceForm() {
    els.maintenanceForm.reset();
    populateSelect($("reMaintenanceUnit"),
      state.units.map(u => ({ value: u.id, label: `${u.unit_number} — ${u.unit_type}` })), null);
    showOverlayAndModal(els.maintenanceFormOverlay, els.maintenanceFormModal);
  }
  function closeMaintenanceForm() {
    hideOverlayAndModal(els.maintenanceFormOverlay, els.maintenanceFormModal, root.querySelector('[data-action="add-maintenance"]'));
  }
  async function onMaintenanceFormSubmit(e) {
    e.preventDefault();
    const payload = {
      unit_id: $("reMaintenanceUnit").value,
      issue: $("reMaintenanceIssue").value.trim(),
      priority: $("reMaintenancePriority").value,
    };
    try {
      await apiSend(`/properties/${state.currentPropertyId}/maintenance`, "POST", payload);
      showToast("Maintenance request logged.", "success");
      closeMaintenanceForm();
      loadMaintenancePanel();
      loadPropertyWorkspace(state.currentPropertyId);
    } catch (err) {
      showToast(err.message || "Unable to log maintenance.", "error");
    }
  }

  // ---------------------------------------------------------------------
  // EXPENSE MODAL
  // ---------------------------------------------------------------------
  function closeExpenseForm() {
    hideOverlayAndModal(els.expenseFormOverlay, els.expenseFormModal, root.querySelector('[data-action="add-expense"]'));
    const expenseId = $("reExpenseFormId").value;
    if (expenseId && state.selectedExpense) openExpenseDetails(expenseId);
  }
  async function onExpenseFormSubmit(e) {
    e.preventDefault();
    const payload = {
      category: $("reExpenseCategory").value,
      amount: Number($("reExpenseAmount").value),
      allocation_basis: $("reExpenseAllocationBasis").value,
      lease_charge_amount: $("reExpenseAllocationBasis").value === "per_lease"
        ? Number($("reExpenseLeaseChargeAmount").value || 0)
        : null,
      supplier: $("reExpenseSupplier").value.trim() || null,
      frequency: $("reExpenseFrequency").value,
      notes: $("reExpenseNotes").value.trim() || null,
    };
    const expenseId = $("reExpenseFormId").value;
    try {
      const saved = expenseId
        ? await apiSend(`/properties/${state.currentPropertyId}/expenses/${expenseId}`, "PUT", payload)
        : await apiSend(`/properties/${state.currentPropertyId}/expenses`, "POST", payload);
      hideOverlayAndModal(els.expenseFormOverlay, els.expenseFormModal);
      showToast(expenseId ? "Expense updated." : "Expense recorded.", "success");
      await loadExpensesPanel();
      await loadPropertyWorkspace(state.currentPropertyId);
      openExpenseDetails(saved.id);
    } catch (err) {
      showToast(err.message || "Unable to save expense.", "error");
    }
  }

  function syncExpenseAllocationFields() {
    const perLease = $("reExpenseAllocationBasis").value === "per_lease";
    $("reExpenseLeaseChargeWrap").hidden = !perLease;
    $("reExpenseLeaseChargeAmount").required = perLease;
    if (perLease && $("reExpenseLeaseChargeAmount").value === "") {
      $("reExpenseLeaseChargeAmount").value = $("reExpenseAmount").value;
    }
  }

  async function saveExpenseAllocation() {
    const expense = state.selectedExpense;
    if (!expense) return;
    const mode = els.expenseAllocationMode.value;
    const unitIds = mode === "include" || mode === "exclude"
      ? [...els.expenseUnitSelection.querySelectorAll('input[type="checkbox"]:checked')].map(input => input.value)
      : [];
    try {
      await apiSend(`/properties/${state.currentPropertyId}/expenses/${expense.id}`, "PUT", {
        allocation_mode: mode,
        unit_ids: unitIds,
      });
      showToast("Expense unit allocation updated.", "success");
      await loadExpensesPanel();
      await loadPropertyWorkspace(state.currentPropertyId);
      openExpenseDetails(expense.id);
    } catch (err) {
      showToast(err.message || "Unable to apply expense to units.", "error");
    }
  }

  // ---------------------------------------------------------------------
  // EVENT WIRING
  // ---------------------------------------------------------------------
  function goToPeopleModule() {
    const url = "/employees/?module=" + encodeURIComponent("Property Management");
    const router = window.loadPage;

    if (typeof router === "function") {
      const peopleLink = document.querySelector('.sidebar_menu a[data-page="people"]');
      if (peopleLink) {
        router(url, peopleLink, "employees");
        return;
      }
    }

    const mainContent = document.getElementById("mainContent");
    if (!mainContent) return;
    mainContent.classList.add("loading");
    fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" } })
      .then(response => {
        if (!response.ok) throw new Error("Could not load Workers & People.");
        return response.text();
      })
      .then(html => {
        mainContent.innerHTML = html;
        if (typeof window.initializeEmployees === "function") {
          window.initializeEmployees();
        }
      })
      .catch(error => {
        console.error("Property Management people loading error:", error);
      })
      .then(() => mainContent.classList.remove("loading"));
  }

  function wireEvents() {
    els.searchInput.addEventListener("input", onSearchInput);
    els.statusFilter.addEventListener("change", onStatusFilterChange);
    els.errorState.querySelector('[data-action="retry-properties"]').addEventListener("click", loadProperties);

    els.grid.addEventListener("click", (e) => {
      if (e.target.closest("[data-action]")) {
        onPropertyGridActionClick(e);
        return;
      }
      const card = e.target.closest(".re-property-card");
      if (card) openProperty(card.dataset.propertyId);
    });
    els.propertyImageInput.addEventListener("change", onPropertyImageInputChange);
    els.grid.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && e.target.classList.contains("re-property-card")) {
        e.preventDefault();
        openProperty(e.target.dataset.propertyId);
      }
    });

    root.querySelector('[data-action="open-people"]').addEventListener("click", goToPeopleModule);
    root.querySelector('[data-action="open-add-property"]').addEventListener("click", openAddPropertyForm);
    root.querySelector('[data-action="edit-property"]').addEventListener("click", openEditPropertyForm);
    root.querySelector('[data-action="property-policies"]').addEventListener("click", () => openPropertyPolicies(false));
    root.querySelectorAll('[data-action="close-property-policies"]').forEach(button =>
      button.addEventListener("click", closePropertyPolicies)
    );
    els.policiesForm.addEventListener("submit", onPropertyPoliciesSubmit);
    els.policiesForm.addEventListener("change", onPolicyFormChange);
    root.querySelector('[data-action="configure-stk-message"]').addEventListener("click", openStkConfig);
    root.querySelectorAll('[data-action="close-stk-config"]').forEach(button =>
      button.addEventListener("click", closeStkConfig)
    );
    root.querySelector('[data-action="save-stk-config"]').addEventListener("click", closeStkConfig);
    $("rePolicyFirstMonthMode").addEventListener("change", syncPolicyAmountFields);
    $("rePolicyDepositMode").addEventListener("change", syncPolicyAmountFields);
    $("rePolicyFrequency").addEventListener("change", syncPolicyFrequencyFields);
    els.propFormOverlay.addEventListener("click", closePropertyForm);
    root.querySelectorAll('[data-action="close-property-form"]').forEach(b => b.addEventListener("click", closePropertyForm));
    els.propForm.addEventListener("submit", onPropertyFormSubmit);
    els.tabs.forEach(tab => tab.addEventListener("click", () => switchTab(tab.dataset.tab)));

    els.buildingsList.addEventListener("click", (event) => {
      const building = event.target.closest("[data-building-id]");
      if (!building) return;
      state.unitFilters.building_id = building.dataset.buildingId;
      state.expandedBuildingId = building.dataset.buildingId;
      els.unitBuildingFilter.value = building.dataset.buildingId;
      switchTab("units");
      loadUnitsPanel();
    });

    els.unitBuildingFilter.addEventListener("change", onUnitBuildingFilterChange);
    els.unitStatusFilter.addEventListener("change", onUnitStatusFilterChange);
    els.unitsGrid.addEventListener("click", (e) => {
      const generateButton = e.target.closest('[data-action="generate-building-units"]');
      if (generateButton) {
        e.stopPropagation();
        openAddUnitsForm("generate", generateButton.dataset.buildingId);
        return;
      }
      const card = e.target.closest(".re-unit-card");
      if (card) {
        openUnitDrawer(card.dataset.unitId);
        return;
      }
      const accordion = e.target.closest(".re-building-accordion-trigger");
      if (accordion) {
        const content = accordion.closest(".re-building-accordion").querySelector(".re-building-accordion-content");
        const expanded = accordion.getAttribute("aria-expanded") === "true";
        accordion.setAttribute("aria-expanded", String(!expanded));
        content.hidden = expanded;
        accordion.closest(".re-building-accordion").classList.toggle("expanded", !expanded);
        state.expandedBuildingId = expanded ? null : accordion.dataset.buildingId;
        accordion.querySelector("small").textContent =
          `${content.querySelectorAll(".re-unit-card").length} unit(s) · click to ${expanded ? "expand" : "collapse"}`;
      }
    });
    els.unitsGrid.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && e.target.classList.contains("re-unit-card")) {
        e.preventDefault();
        openUnitDrawer(e.target.dataset.unitId);
      }
    });

    root.querySelector('[data-action="add-building"]').addEventListener("click", openAddBuildingForm);
    root.querySelector('[data-action="add-unit"]').addEventListener("click", () => openAddUnitsForm("manual"));
    els.buildingFormOverlay.addEventListener("click", closeBuildingForm);
    root.querySelector('[data-action="close-building-form"]').addEventListener("click", closeBuildingForm);
    els.buildingForm.addEventListener("submit", onBuildingFormSubmit);

    els.unitFormOverlay.addEventListener("click", closeUnitsForm);
    root.querySelector('[data-action="close-unit-form"]').addEventListener("click", closeUnitsForm);
    root.querySelector('[data-action="generate-unit-numbers"]').addEventListener("click", onGenerateUnitNumbers);
    root.querySelector('[data-action="save-units"]').addEventListener("click", onSaveGeneratedUnits);
    root.querySelector('[data-action="save-manual-unit"]').addEventListener("click", onSaveManualUnit);
    // Route "+ Building" area also needs an entry point to add units directly for an existing building:
    els.unitDrawerOverlay.addEventListener("click", closeUnitDrawer);
    root.querySelector('[data-action="close-unit-drawer"]').addEventListener("click", closeUnitDrawer);
    root.querySelector('[data-action="edit-unit"]').addEventListener("click", editSelectedUnit);
    root.querySelector('[data-action="delete-unit"]').addEventListener("click", deleteSelectedUnit);
    root.querySelector('[data-action="open-assign-tenant"]').addEventListener("click", openLeaseForm);
    root.querySelector('[data-action="terminate-lease"]').addEventListener("click", onTerminateLease);

    els.leaseFormOverlay.addEventListener("click", closeLeaseForm);
    root.querySelector('[data-action="close-lease-form"]').addEventListener("click", closeLeaseForm);
    els.leaseForm.addEventListener("submit", onLeaseFormSubmit);
    $("reLeaseStartDate").addEventListener("input", refreshLeasePolicyPreview);
    $("reLeaseRent").addEventListener("input", refreshLeasePolicyPreview);

    root.querySelector('[data-action="add-maintenance"]').addEventListener("click", openMaintenanceForm);
    els.maintenanceFormOverlay.addEventListener("click", closeMaintenanceForm);
    root.querySelector('[data-action="close-maintenance-form"]').addEventListener("click", closeMaintenanceForm);
    els.maintenanceForm.addEventListener("submit", onMaintenanceFormSubmit);

    root.querySelector('[data-action="add-expense"]').addEventListener("click", () => openExpenseForm());
    els.expenseFormOverlay.addEventListener("click", closeExpenseForm);
    root.querySelectorAll('[data-action="close-expense-form"]').forEach(button =>
      button.addEventListener("click", closeExpenseForm)
    );
    els.expenseForm.addEventListener("submit", onExpenseFormSubmit);
    $("reExpenseAllocationBasis").addEventListener("change", syncExpenseAllocationFields);
    els.expensesList.addEventListener("click", event => {
      const row = event.target.closest("[data-expense-id]");
      if (row) openExpenseDetails(row.dataset.expenseId);
    });
    els.expenseAllocationMode.addEventListener("change", onExpenseAllocationModeChange);
    els.expenseDetailsOverlay.addEventListener("click", closeExpenseDetails);
    root.querySelectorAll('[data-action="close-expense-details"]').forEach(button =>
      button.addEventListener("click", closeExpenseDetails)
    );
    root.querySelector('[data-action="edit-expense"]').addEventListener("click", () => {
      if (state.selectedExpense) openExpenseForm(state.selectedExpense);
    });
    root.querySelector('[data-action="save-expense-allocation"]').addEventListener("click", saveExpenseAllocation);

    els.leasesList.addEventListener("click", event => {
      const row = event.target.closest("[data-lease-id]");
      if (row) openLeaseDetails(row.dataset.leaseId);
    });
    els.leaseStatusFilter.addEventListener("change", loadLeasesPanel);
    els.leaseDetailsOverlay.addEventListener("click", closeLeaseDetails);
    root.querySelectorAll('[data-action="close-lease-details"]').forEach(button =>
      button.addEventListener("click", closeLeaseDetails)
    );
    root.querySelector('[data-action="record-lease-payment"]').addEventListener("click", openLeasePaymentForm);
    root.querySelector('[data-action="renew-lease"]').addEventListener("click", openLeaseRenewForm);
    root.querySelector('[data-action="terminate-selected-lease"]').addEventListener("click", terminateSelectedLease);
    els.leasePaymentOverlay.addEventListener("click", closeLeasePaymentForm);
    root.querySelectorAll('[data-action="close-lease-payment"]').forEach(button =>
      button.addEventListener("click", closeLeasePaymentForm)
    );
    els.leasePaymentForm.addEventListener("submit", onLeasePaymentSubmit);
    $("reLeasePaymentPeriod").addEventListener("change", refreshLeasePaymentPeriod);
    $("reLeasePaymentType").addEventListener("change", refreshLeasePaymentPeriod);
    $("reLeasePaymentDate").addEventListener("change", refreshLeasePaymentPeriod);
    $("reLeasePaymentWaiveLateFee").addEventListener("change", refreshLeasePaymentPeriod);
    els.leaseRenewOverlay.addEventListener("click", closeLeaseRenewForm);
    root.querySelectorAll('[data-action="close-lease-renew"]').forEach(button =>
      button.addEventListener("click", closeLeaseRenewForm)
    );
    els.leaseRenewForm.addEventListener("submit", onLeaseRenewSubmit);

    els.tenantsList.addEventListener("click", (event) => {
      const row = event.target.closest("[data-tenant-id]");
      if (row) {
        const tenant = state.tenants.find(item => item.id === row.dataset.tenantId);
        if (tenant) openTenantDetails(tenant);
      }
    });
    els.tenantDetailsOverlay.addEventListener("click", closeTenantDetails);
    root.querySelectorAll('[data-action="close-tenant-details"]').forEach(button =>
      button.addEventListener("click", closeTenantDetails)
    );
    root.querySelector('[data-action="send-tenant-message"]').addEventListener("click", sendTenantMessage);
    root.querySelector('[data-action="share-tenant-invite"]').addEventListener("click", shareTenantInvitation);

    // Escape closes whichever overlay is currently open.
    document.addEventListener("keydown", (e) => {
      if (!els.policiesModal.hidden && state.policySetupRequired && e.key === "Tab") {
        const activeModal = !els.stkConfigModal.hidden ? els.stkConfigModal : els.policiesModal;
        const focusable = [...activeModal.querySelectorAll(
          'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
        )].filter(item => !item.hidden && item.offsetParent !== null);
        if (focusable.length) {
          const first = focusable[0];
          const last = focusable[focusable.length - 1];
          if (e.shiftKey && (document.activeElement === first || !activeModal.contains(document.activeElement))) {
            e.preventDefault();
            last.focus();
          } else if (!e.shiftKey && (document.activeElement === last || !activeModal.contains(document.activeElement))) {
            e.preventDefault();
            first.focus();
          }
        }
      }
      if (e.key !== "Escape") return;
      if (!els.stkConfigModal.hidden) {
        closeStkConfig();
        e.preventDefault();
        return;
      }
      if (!els.policiesModal.hidden) {
        if (state.policySetupRequired) e.preventDefault();
        else closePropertyPolicies();
        return;
      }
      if (!els.leaseRenewModal.hidden) closeLeaseRenewForm();
      else if (!els.leasePaymentModal.hidden) closeLeasePaymentForm();
      else if (!els.leaseDetailsModal.hidden) closeLeaseDetails();
      else if (!els.expenseDetailsModal.hidden) closeExpenseDetails();
      if (!els.expenseFormModal.hidden) closeExpenseForm();
      else if (!els.maintenanceFormModal.hidden) closeMaintenanceForm();
      else if (!els.leaseFormModal.hidden) closeLeaseForm();
      else if (!els.unitFormModal.hidden) closeUnitsForm();
      else if (!els.buildingFormModal.hidden) closeBuildingForm();
      else if (!els.propFormModal.hidden) closePropertyForm();
      else if (!els.unitDrawer.hidden) closeUnitDrawer();
      else if (!els.tenantDetailsModal.hidden) closeTenantDetails();
    });
  }

  // ---------------------------------------------------------------------
  // BOOTSTRAP
  // ---------------------------------------------------------------------
  wireEvents();
  renderBreadcrumbs();
  loadOverview();
}

// Dashboard loader wiring example (data-page="real-estate"):
//
//   function loadPage(pageName) {
//       fetch(`/dashboard/${pageName}`).then(r => r.text()).then(html => {
//           document.getElementById("pageContainer").innerHTML = html;
//           if (pageName === "real-estate") initializeRealEstate();
//       });
//   }
//
// No DOMContentLoaded listener here on purpose — the page is injected
// dynamically and initializeRealEstate() is the sole entry point.
    //openAddPropertyForm
