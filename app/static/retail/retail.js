function initializeRetail() {
    const root = document.getElementById("retailPage");
    if (!root) {
        console.warn("Retail page root not found.");
        return;
    }

    // Guard against duplicate initialization if the user navigates away and back
    if (root.dataset.retailInitialized === "true") {
        return;
    }
    root.dataset.retailInitialized = "true";

    const API_BASE = "/retail/api";

    // ---------------------------------------------------------------
    // STATE
    // ---------------------------------------------------------------
    const state = {
        units: [],
        currentUnit: null,
        activeTab: "overview",
        permissions: {},
        rootPermissions: {},
        posCart: [],       // [{product_id, name, unit_price, quantity}]
        posPaymentMethod: "Cash",
        posProducts: [],
        unitStatus: "active",
        unitSort: "name_asc",
    };

    try {
        state.permissions = JSON.parse(root.dataset.permissions || "{}");
    } catch (e) {
        state.permissions = {};
    }
    state.rootPermissions = Object.assign({}, state.permissions);

    function applyPermissions(permissions) {
        state.permissions = permissions || {};
        root.querySelectorAll("[data-retail-permission]").forEach(element => {
            const permission = element.dataset.retailPermission;
            const allowed = state.permissions[permission] === true;
            element.hidden = !allowed;
            element.style.display = allowed ? "" : "none";
        });
    }

    function firstVisibleTab() {
        const tab = [...document.querySelectorAll("#unitTabs .tab-btn")]
            .find(button => !button.hidden);
        return tab ? tab.dataset.tab : null;
    }

    applyPermissions(state.permissions);

    // ---------------------------------------------------------------
    // API HELPERS
    // ---------------------------------------------------------------
    async function handleResponse(res) {
        let body = null;
        try { body = await res.json(); } catch (e) { /* no body */ }
        if (!res.ok) {
            if (body && body.code === "operating_unit_limit_reached") {
                if (typeof window.handleOperatingUnitLimit === "function") {
                    window.handleOperatingUnitLimit(body);
                }
                throw new Error("No retail unit was created. Upgrade the workspace plan, then try again.");
            }
            const message = (body && body.error) ? body.error : `Request failed (${res.status})`;
            throw new Error(message);
        }
        return body;
    }

    async function apiGet(path) {
        try {
            const res = await fetch(`${API_BASE}${path}`);
            return await handleResponse(res);
        } catch (err) {
            showToast(err.message || "Network error", "error");
            throw err;
        }
    }

    async function apiPost(path, payload) {
        try {
            const res = await fetch(`${API_BASE}${path}`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload || {}),
            });
            return await handleResponse(res);
        } catch (err) {
            showToast(err.message || "Network error", "error");
            throw err;
        }
    }

    async function apiPut(path, payload) {
        try {
            const res = await fetch(`${API_BASE}${path}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload || {}),
            });
            return await handleResponse(res);
        } catch (err) {
            showToast(err.message || "Network error", "error");
            throw err;
        }
    }

    async function apiDelete(path) {
        try {
            const res = await fetch(`${API_BASE}${path}`, { method: "DELETE" });
            return await handleResponse(res);
        } catch (err) {
            showToast(err.message || "Network error", "error");
            throw err;
        }
    }

    // ---------------------------------------------------------------
    // UTIL
    // ---------------------------------------------------------------
    function money(n) {
        n = Number(n) || 0;
        return "KSh " + n.toLocaleString(undefined, { maximumFractionDigits: 0 });
    }

    function escapeHtml(value) {
        return String(value == null ? "" : value).replace(/[&<>"']/g, character => ({
            "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
        })[character]);
    }

    function timeAgo(isoString) {
        if (!isoString) return "";
        const diffMs = Date.now() - new Date(isoString + "Z").getTime();
        const mins = Math.floor(diffMs / 60000);
        if (mins < 1) return "just now";
        if (mins < 60) return `${mins}m ago`;
        const hrs = Math.floor(mins / 60);
        if (hrs < 24) return `${hrs}h ago`;
        return `${Math.floor(hrs / 24)}d ago`;
    }

    function showToast(message, type) {
        const container = document.getElementById("toastContainer");
        if (!container) return;
        const toast = document.createElement("div");
        toast.className = "toast" + (type === "error" ? " toast-error" : type === "success" ? " toast-success" : "");
        toast.textContent = message;
        container.appendChild(toast);
        setTimeout(() => toast.remove(), 3200);
    }

    function el(html) {
        const wrapper = document.createElement("div");
        wrapper.innerHTML = html.trim();
        return wrapper.firstElementChild;
    }

    // ---------------------------------------------------------------
    // MODALS
    // ---------------------------------------------------------------
    const overlay = document.getElementById("modalOverlay");

    function openModal(modalId) {
        overlay.hidden = false;
        overlay.querySelectorAll(".modal").forEach(m => m.hidden = true);
        const modal = document.getElementById(modalId);
        if (modal) modal.hidden = false;
    }

    function closeModal() {
        overlay.hidden = true;
        overlay.querySelectorAll(".modal").forEach(m => m.hidden = true);
    }

    overlay.addEventListener("click", (e) => {
        if (e.target === overlay || e.target.hasAttribute("data-close")) closeModal();
    });

    // ---------------------------------------------------------------
    // PARENT VIEW
    // ---------------------------------------------------------------
    async function loadParentView(status = state.unitStatus) {
        state.unitStatus = status;
        showParentView();
        try {
            const units = await apiGet(`/units?status=${encodeURIComponent(status)}`);
            state.units = units;
            renderUnitsGrid(units);
        } catch (e) { /* toast already shown */ }
    }

    function renderUnitsGrid(units) {
        const grid = document.getElementById("unitsGrid");
        const emptyState = document.getElementById("unitsEmptyState");
        const noResults = document.getElementById("unitsNoResults");
        const search = (document.getElementById("unitSearch").value || "").trim().toLocaleLowerCase();
        const filtered = units.filter(unit => [unit.name, unit.location, unit.address, unit.phone, unit.business_type]
            .some(value => String(value || "").toLocaleLowerCase().includes(search)));
        filtered.sort((a, b) => {
            if (state.unitSort === "recent") {
                return String(b.created_at || "").localeCompare(String(a.created_at || ""));
            }
            const comparison = String(a.name || "").localeCompare(String(b.name || ""), undefined, { sensitivity: "base" });
            return state.unitSort === "name_desc" ? -comparison : comparison;
        });
        document.getElementById("unitResultCount").textContent = `${filtered.length} ${filtered.length === 1 ? "unit" : "units"}`;
        emptyState.hidden = units.length > 0 || state.unitStatus !== "active";
        noResults.hidden = filtered.length > 0 || emptyState.hidden === false;
        if (filtered.length === 0) {
            grid.innerHTML = "";
            noResults.textContent = units.length
                ? "No units match your search."
                : state.unitStatus === "archived" ? "No archived units." : "";
            return;
        }
        emptyState.hidden = true;
        noResults.hidden = true;
        grid.innerHTML = filtered.map(unit => {
            const permissions = unit.permissions || {};
            const archived = unit.status === "inactive";
            const actions = [];
            if (archived && permissions.canArchiveUnit) {
                actions.push('<button type="button" data-unit-action="restore"><i class="fa-solid fa-box-open"></i> Restore unit</button>');
            } else if (!archived && permissions.canArchiveUnit) {
                actions.push('<button type="button" data-unit-action="archive"><i class="fa-solid fa-box-archive"></i> Archive unit</button>');
            }
            if (archived && permissions.canDeleteUnit) {
                actions.push('<button type="button" class="danger" data-unit-action="permanent"><i class="fa-solid fa-trash-can"></i> Delete permanently</button>');
            }
            const menu = actions.length ? `
                <div class="unit-card-actions">
                    <button type="button" class="unit-menu-toggle" aria-label="Actions for ${escapeHtml(unit.name)}" aria-expanded="false">
                        <i class="fa-solid fa-ellipsis-vertical" aria-hidden="true"></i>
                    </button>
                    <div class="unit-actions-menu" hidden>${actions.join("")}</div>
                </div>` : "";
            return `
            <div class="unit-card" data-unit-id="${unit.id}" data-unit-archived="${archived ? "true" : "false"}" tabindex="0" role="group" aria-label="${escapeHtml(unit.name)}">
                ${menu}
                <span class="unit-badge${archived ? " archived" : ""}">${archived ? "Archived" : "Active"}</span>
                <div class="unit-name">${escapeHtml(unit.name)}</div>
                <div class="unit-location"><i class="fa-solid fa-location-dot" aria-hidden="true"></i> ${escapeHtml(unit.location)}</div>
                <div class="unit-meta">
                    <span><i class="fa-solid fa-phone" aria-hidden="true"></i> ${escapeHtml(unit.phone || "No phone number")}</span>
                    <span>${escapeHtml(unit.business_type)}</span>
                </div>
            </div>`;
        }).join("");
        grid.querySelectorAll(".unit-card").forEach(card => {
            card.addEventListener("click", event => {
                if (event.target.closest(".unit-card-actions")) return;
                if (card.dataset.unitArchived === "true") return;
                openUnit(card.dataset.unitId);
            });
            card.addEventListener("keydown", event => {
                if ((event.key === "Enter" || event.key === " ") && !event.target.closest(".unit-card-actions")) {
                    event.preventDefault();
                    if (card.dataset.unitArchived !== "true") openUnit(card.dataset.unitId);
                }
            });
            const toggle = card.querySelector(".unit-menu-toggle");
            if (!toggle) return;
            const menu = card.querySelector(".unit-actions-menu");
            toggle.addEventListener("click", event => {
                event.stopPropagation();
                const willOpen = menu.hidden;
                grid.querySelectorAll(".unit-actions-menu").forEach(other => { other.hidden = true; });
                grid.querySelectorAll(".unit-menu-toggle").forEach(other => other.setAttribute("aria-expanded", "false"));
                menu.hidden = !willOpen;
                toggle.setAttribute("aria-expanded", String(willOpen));
            });
            menu.querySelectorAll("[data-unit-action]").forEach(button => {
                button.addEventListener("click", event => {
                    event.stopPropagation();
                    manageUnit(card.dataset.unitId, button.dataset.unitAction, card.querySelector(".unit-name").textContent);
                });
            });
        });
    }

    async function manageUnit(unitId, action, name) {
        if (action === "permanent" && !window.confirm(
            `Permanently delete "${name}"? This cannot be undone. Units with sales, stock movements or employee records cannot be deleted.`
        )) return;
        try {
            if (action === "permanent") await apiDelete(`/units/${unitId}/permanent`);
            else await apiPost(`/units/${unitId}/${action}`, {});
            showToast(action === "archive" ? "Retail unit archived" : action === "restore" ? "Retail unit restored" : "Retail unit permanently deleted", "success");
            await loadParentView();
        } catch (e) { /* toast shown */ }
    }

    document.getElementById("unitSearch").addEventListener("input", () => renderUnitsGrid(state.units));
    document.getElementById("unitSort").addEventListener("change", event => {
        state.unitSort = event.target.value;
        renderUnitsGrid(state.units);
    });
    document.getElementById("unitStatusFilter").addEventListener("change", event => {
        document.getElementById("unitSearch").value = "";
        loadParentView(event.target.value);
    });

    function showParentView() {
        applyPermissions(state.rootPermissions);
        document.getElementById("retailParentView").hidden = false;
        document.getElementById("retailUnitView").hidden = true;
    }

    // ---------------------------------------------------------------
    // ADD UNIT / INVITE USER
    // ---------------------------------------------------------------
    document.getElementById("btnAddUnit").addEventListener("click", () => openModal("modalAddUnit"));
    document.getElementById("btnAddUnitEmpty").addEventListener("click", () => openModal("modalAddUnit"));

    document.getElementById("btnSaveUnit").addEventListener("click", async () => {
        const name = document.getElementById("unitFormName").value.trim();
        if (!name) { showToast("Unit name is required", "error"); return; }
        try {
            await apiPost("/units", {
                name,
                location: document.getElementById("unitFormLocation").value.trim(),
                address: document.getElementById("unitFormAddress").value.trim(),
                latitude: document.getElementById("unitFormLatitude").value,
                longitude: document.getElementById("unitFormLongitude").value,
                phone: document.getElementById("unitFormPhone").value.trim(),
                business_type: document.getElementById("unitFormType").value.trim() || "General",
            });
            closeModal();
            showToast("Retail unit added", "success");
            ["unitFormName", "unitFormLocation", "unitFormAddress", "unitFormLatitude", "unitFormLongitude", "unitFormPhone", "unitFormType"]
                .forEach(id => document.getElementById(id).value = "");
            document.querySelector("#retailUnitLocationButton .location_text").textContent = "Choose location on map";
            loadParentView();
        } catch (e) { /* toast shown */ }
    });

    document.getElementById("btnInviteUser").addEventListener("click", async () => {
        const unitSelect = document.getElementById("inviteFormUnit");
        const roleSelect = document.getElementById("inviteFormRole");
        unitSelect.innerHTML = state.units.map(u => `<option value="${u.id}">${u.name}</option>`).join("");
        roleSelect.innerHTML = ["Manager", "Cashier", "Stock Manager", "Supervisor", "Accountant"]
            .map(r => `<option value="${r}">${r}</option>`).join("");
        openModal("modalInviteUser");
    });

    document.getElementById("btnSaveInvite").addEventListener("click", async () => {
        const name = document.getElementById("inviteFormName").value.trim();
        const contact = document.getElementById("inviteFormContact").value.trim();
        if (!name || !contact) { showToast("Name and contact are required", "error"); return; }
        try {
            await apiPost("/users/invite", {
                name,
                contact,
                retail_unit_id: document.getElementById("inviteFormUnit").value,
                role: document.getElementById("inviteFormRole").value,
            });
            closeModal();
            showToast("Invite sent", "success");
            ["inviteFormName", "inviteFormContact"].forEach(id => document.getElementById(id).value = "");
        } catch (e) { /* toast shown */ }
    });

    // ---------------------------------------------------------------
    // UNIT WORKSPACE
    // ---------------------------------------------------------------
    async function openUnit(unitId) {
        try {
            const unit = await apiGet(`/units/${unitId}`);
            state.currentUnit = unit;
            applyPermissions(unit.permissions);
            document.getElementById("retailParentView").hidden = true;
            document.getElementById("retailUnitView").hidden = false;
            document.getElementById("unitBreadcrumbName").textContent = unit.name;
            document.getElementById("unitTitle").textContent = unit.name;
            document.getElementById("unitSubtitle").textContent = unit.location;
            const initialTab = firstVisibleTab();
            if (initialTab) switchTab(initialTab);
        } catch (e) { /* toast shown */ }
    }

    document.getElementById("unitBreadcrumbs").addEventListener("click", (e) => {
        if (e.target.dataset.nav === "parent") loadParentView();
    });

    document.getElementById("unitTabs").addEventListener("click", (e) => {
        const btn = e.target.closest(".tab-btn");
        if (btn) switchTab(btn.dataset.tab);
    });

    function switchTab(tab) {
        const tabButton = document.querySelector(`#unitTabs .tab-btn[data-tab="${tab}"]`);
        if (!tabButton || tabButton.hidden) return;
        state.activeTab = tab;
        document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
        document.querySelectorAll(".tab-panel").forEach(p => p.classList.toggle("active", p.dataset.panel === tab));
        loadTab(tab);
    }

    function loadTab(tab) {
        const unitId = state.currentUnit.id;
        if (tab === "overview") loadOverviewTab(unitId);
        else if (tab === "pos") loadPosTab(unitId);
        else if (tab === "products") loadProductsTab(unitId);
        else if (tab === "sales") loadSalesTab(unitId);
        else if (tab === "customers") loadCustomersTab(unitId);
        else if (tab === "employees") loadEmployeesTab(unitId);
        else if (tab === "attendance") loadAttendanceTab(unitId);
    }

    // ---- Overview ----
    async function loadOverviewTab(unitId) {
        try {
            const requests = [];
            const activityIndex = state.permissions.canViewRetail
                ? requests.push(apiGet(`/units/${unitId}/activity`)) - 1 : null;
            const productsIndex = state.permissions.canViewProducts || state.permissions.canViewInventory
                ? requests.push(apiGet(`/units/${unitId}/products`)) - 1 : null;
            const results = await Promise.all(requests);
            const activity = activityIndex === null ? [] : results[activityIndex];
            const products = productsIndex === null ? [] : results[productsIndex];

            const feed = document.getElementById("unitActivityFeed");
            feed.innerHTML = state.permissions.canViewRetail && activity.length
                ? activity.map(a => `<li><span class="activity-time">${timeAgo(a.timestamp)}</span>${escapeHtml(a.message)}</li>`).join("")
                : `<li class="empty-hint">${state.permissions.canViewRetail ? "No recent activity" : "Activity access is not available"}</li>`;

            const lowStock = state.permissions.canViewInventory
                ? products.filter(p => p.stock_quantity <= p.low_stock_threshold) : [];
            const lowStockEl = document.getElementById("unitLowStockList");
            lowStockEl.innerHTML = !state.permissions.canViewInventory
                ? `<li class="empty-hint">Inventory access is not available</li>`
                : lowStock.length
                ? lowStock.map(p => `<li>${escapeHtml(p.name)} — ${p.stock_quantity} ${escapeHtml(p.unit_of_measure)} left</li>`).join("")
                : `<li class="empty-hint">Nothing running low</li>`;
        } catch (e) { /* toast shown */ }
    }

    // ---- POS ----
    async function loadPosTab(unitId) {
        state.posCart = [];
        renderCart();
        await refreshPosProducts(unitId, "");
        const search = document.getElementById("posSearch");
        search.value = "";
        search.oninput = () => refreshPosProducts(unitId, search.value.trim());
    }

    async function refreshPosProducts(unitId, search) {
        try {
            const query = search ? `?search=${encodeURIComponent(search)}` : "";
            const products = await apiGet(`/units/${unitId}/pos/products${query}`);
            state.posProducts = products;
            renderPosProductList(products);
        } catch (e) { /* toast shown */ }
    }

    function renderPosProductList(products) {
        const list = document.getElementById("posProductList");
        if (!products.length) {
            list.innerHTML = `<p class="empty-hint">No products found</p>`;
            return;
        }
        list.innerHTML = products.map(p => `
            <div class="pos-product-row">
                <div>
                    <div class="pos-product-name">${escapeHtml(p.name)}</div>
                    <div class="pos-product-price">${money(p.selling_price)} / ${escapeHtml(p.unit_of_measure)} · ${p.stock_quantity} in stock</div>
                </div>
                <button class="pos-add-btn" data-product-id="${p.id}">+</button>
            </div>
        `).join("");
        list.querySelectorAll(".pos-add-btn").forEach(btn => {
            btn.addEventListener("click", () => addToCart(btn.dataset.productId));
        });
    }

    function addToCart(productId) {
        const product = state.posProducts.find(p => String(p.id) === String(productId));
        if (!product) return;
        const existing = state.posCart.find(i => i.product_id === productId);
        if (existing) {
            if (existing.quantity + 1 > product.stock_quantity) {
                showToast("Not enough stock", "error");
                return;
            }
            existing.quantity += 1;
        } else {
            state.posCart.push({ product_id: productId, name: product.name, unit_price: product.selling_price, quantity: 1 });
        }
        renderCart();
    }

    function removeFromCart(productId) {
        state.posCart = state.posCart.filter(i => i.product_id !== productId);
        renderCart();
    }

    function renderCart() {
        const container = document.getElementById("posCartItems");
        if (!state.posCart.length) {
            container.innerHTML = `<p class="empty-hint">No items added yet</p>`;
        } else {
            container.innerHTML = state.posCart.map(i => `
                <div class="pos-cart-item">
                    <span>${escapeHtml(i.name)} — ${i.quantity} × ${money(i.unit_price)}</span>
                    <span>${money(i.quantity * i.unit_price)}<span class="cart-item-remove" data-remove="${i.product_id}"> &times;</span></span>
                </div>
            `).join("");
            container.querySelectorAll("[data-remove]").forEach(elm => {
                elm.addEventListener("click", () => removeFromCart(elm.dataset.remove));
            });
        }
        const total = state.posCart.reduce((sum, i) => sum + i.quantity * i.unit_price, 0);
        document.getElementById("posCartTotal").textContent = money(total);
    }

    document.getElementById("posPaymentMethods").addEventListener("click", (e) => {
        const btn = e.target.closest(".pay-method-btn");
        if (!btn) return;
        state.posPaymentMethod = btn.dataset.method;
        document.querySelectorAll(".pay-method-btn").forEach(b => b.classList.toggle("active", b === btn));
    });

    document.getElementById("btnCompleteSale").addEventListener("click", async () => {
        if (!state.posCart.length) { showToast("Add at least one item", "error"); return; }
        try {
            const sale = await apiPost(`/units/${state.currentUnit.id}/sales`, {
                items: state.posCart.map(i => ({ product_id: i.product_id, quantity: i.quantity })),
                payment_method: state.posPaymentMethod,
            });
            showToast(`Sale completed — ${sale.reference}`, "success");
            state.posCart = [];
            renderCart();
            refreshPosProducts(state.currentUnit.id, "");
        } catch (e) { /* toast shown */ }
    });

    // ---- Products ----
    async function loadProductsTab(unitId) {
        const search = document.getElementById("productSearch");
        search.value = "";
        search.oninput = () => renderProductsTable(state._allProducts.filter(p =>
            p.name.toLowerCase().includes(search.value.trim().toLowerCase())));
        try {
            const products = await apiGet(`/units/${unitId}/products`);
            state._allProducts = products;
            renderProductsTable(products);
        } catch (e) { /* toast shown */ }
    }

    function renderProductsTable(products) {
        const tbody = document.getElementById("productsTableBody");
        if (!products.length) {
            tbody.innerHTML = `<tr><td colspan="6" class="empty-hint">No products found</td></tr>`;
            return;
        }
        tbody.innerHTML = products.map(p => {
            const low = p.stock_quantity <= p.low_stock_threshold;
            return `
            <tr>
                <td>${escapeHtml(p.name)}</td>
                <td>${escapeHtml(p.category)}</td>
                <td>${escapeHtml(p.unit_of_measure)}</td>
                <td>${money(p.selling_price)}</td>
                <td>${state.permissions.canViewInventory
                    ? `${p.stock_quantity} ${low ? '<span class="badge badge-warning">Low</span>' : ""}`
                    : "—"}</td>
                <td>
                    ${state.permissions.canReceiveStock ? `<button class="btn btn-secondary btn-sm" data-restock="${p.id}">+ Stock</button>` : ""}
                </td>
            </tr>`;
        }).join("");
        tbody.querySelectorAll("[data-restock]").forEach(btn => {
            btn.addEventListener("click", async () => {
                const amount = prompt("Add how many units to stock?", "10");
                if (amount === null) return;
                const change = parseFloat(amount);
                if (isNaN(change) || change === 0) { showToast("Enter a valid quantity", "error"); return; }
                try {
                    await apiPut(`/products/${btn.dataset.restock}`, { stock_adjustment: change, note: "Manual restock" });
                    showToast("Stock updated", "success");
                    loadProductsTab(state.currentUnit.id);
                } catch (e) { /* toast shown */ }
            });
        });
    }

    document.getElementById("btnAddProduct").addEventListener("click", () => {
        const uom = document.getElementById("productFormUom");
        uom.innerHTML = ["piece", "kg", "g", "litre", "ml", "box", "packet", "dozen", "metre"]
            .map(u => `<option value="${u}">${u}</option>`).join("");
        openModal("modalAddProduct");
    });

    document.getElementById("btnSaveProduct").addEventListener("click", async () => {
        const name = document.getElementById("productFormName").value.trim();
        if (!name) { showToast("Product name is required", "error"); return; }
        try {
            await apiPost(`/units/${state.currentUnit.id}/products`, {
                name,
                category: document.getElementById("productFormCategory").value.trim() || "General",
                unit_of_measure: document.getElementById("productFormUom").value,
                selling_price: parseFloat(document.getElementById("productFormPrice").value) || 0,
                cost_price: parseFloat(document.getElementById("productFormCost").value) || 0,
                stock_quantity: parseFloat(document.getElementById("productFormStock").value) || 0,
                low_stock_threshold: parseFloat(document.getElementById("productFormThreshold").value) || 5,
            });
            closeModal();
            showToast("Product added", "success");
            ["productFormName", "productFormCategory", "productFormPrice", "productFormCost", "productFormStock"]
                .forEach(id => document.getElementById(id).value = "");
            loadProductsTab(state.currentUnit.id);
        } catch (e) { /* toast shown */ }
    });

    // ---- Sales ----
    async function loadSalesTab(unitId) {
        try {
            const sales = await apiGet(`/units/${unitId}/sales`);
            const tbody = document.getElementById("salesTableBody");
            tbody.innerHTML = sales.length ? sales.map(s => `
                <tr>
                    <td>${s.reference}</td>
                    <td>${s.items.map(i => `${i.quantity} × ${escapeHtml(i.name)}`).join(", ")}</td>
                    <td>${money(s.total_amount)}</td>
                    <td>${escapeHtml(s.payment_method)}</td>
                    <td>${timeAgo(s.timestamp)}</td>
                </tr>
            `).join("") : `<tr><td colspan="5" class="empty-hint">No sales yet</td></tr>`;
        } catch (e) { /* toast shown */ }
    }

    // ---- Customers ----
    async function loadCustomersTab(unitId) {
        try {
            const customers = await apiGet(`/units/${unitId}/customers`);
            const tbody = document.getElementById("customersTableBody");
            tbody.innerHTML = customers.length ? customers.map(c => `
                <tr>
                    <td>${escapeHtml(c.name)}</td>
                    <td>${escapeHtml(c.phone || "—")}</td>
                    <td>${money(c.total_spent)}</td>
                    <td>${timeAgo(c.last_visit)}</td>
                </tr>
            `).join("") : `<tr><td colspan="4" class="empty-hint">No customers yet</td></tr>`;
        } catch (e) { /* toast shown */ }
    }

    document.getElementById("btnAddCustomer").addEventListener("click", () => openModal("modalAddCustomer"));
    document.getElementById("btnSaveCustomer").addEventListener("click", async () => {
        const name = document.getElementById("customerFormName").value.trim();
        if (!name) { showToast("Customer name is required", "error"); return; }
        try {
            await apiPost(`/units/${state.currentUnit.id}/customers`, {
                name, phone: document.getElementById("customerFormPhone").value.trim(),
            });
            closeModal();
            showToast("Customer added", "success");
            ["customerFormName", "customerFormPhone"].forEach(id => document.getElementById(id).value = "");
            loadCustomersTab(state.currentUnit.id);
        } catch (e) { /* toast shown */ }
    });

    // ---- Employees ----
    async function loadEmployeesTab(unitId) {
        try {
            const employees = await apiGet(`/units/${unitId}/employees`);
            const tbody = document.getElementById("employeesTableBody");
            tbody.innerHTML = employees.length ? employees.map(e => `
                <tr>
                    <td>${escapeHtml(e.name)}</td>
                    <td>${escapeHtml(e.role)}</td>
                    <td>${escapeHtml(e.employment_basis)}</td>
                    ${state.permissions.canViewPayroll
                        ? `<td>${escapeHtml(e.payment_frequency)}</td><td>${money(e.payment_amount)}</td>`
                        : ""}
                </tr>
            `).join("") : `<tr><td colspan="${state.permissions.canViewPayroll ? 5 : 3}" class="empty-hint">No employees yet</td></tr>`;
        } catch (e) { /* toast shown */ }
    }

    document.getElementById("btnAddEmployee").addEventListener("click", () => {
        document.getElementById("employeeFormRole").innerHTML =
            ["Manager", "Cashier", "Stock Manager", "Supervisor", "Accountant"].map(r => `<option value="${r}">${r}</option>`).join("");
        document.getElementById("employeeFormBasis").innerHTML =
            ["Permanent", "Contract", "Casual", "Part-time", "Temporary", "Commission"].map(b => `<option value="${b}">${b}</option>`).join("");
        document.getElementById("employeeFormFrequency").innerHTML =
            ["Daily", "Weekly", "Biweekly", "Monthly"].map(f => `<option value="${f}">${f}</option>`).join("");
        openModal("modalAddEmployee");
    });

    document.getElementById("btnSaveEmployee").addEventListener("click", async () => {
        const name = document.getElementById("employeeFormName").value.trim();
        if (!name) { showToast("Employee name is required", "error"); return; }
        try {
            const employee = {
                name,
                phone: document.getElementById("employeeFormPhone").value.trim(),
                role: document.getElementById("employeeFormRole").value,
                employment_basis: document.getElementById("employeeFormBasis").value,
            };
            if (state.permissions.canEditPayroll) {
                employee.payment_frequency = document.getElementById("employeeFormFrequency").value;
                employee.payment_amount = parseFloat(document.getElementById("employeeFormAmount").value) || 0;
            }
            await apiPost(`/units/${state.currentUnit.id}/employees`, employee);
            closeModal();
            showToast("Employee added", "success");
            ["employeeFormName", "employeeFormPhone", "employeeFormAmount"].forEach(id => document.getElementById(id).value = "");
            loadEmployeesTab(state.currentUnit.id);
        } catch (e) { /* toast shown */ }
    });

    // ---- Attendance ----
    async function loadAttendanceTab(unitId) {
        try {
            const records = await apiGet(`/units/${unitId}/attendance`);
            const tbody = document.getElementById("attendanceTableBody");
            tbody.innerHTML = records.length ? records.map(r => `
                <tr>
                    <td>${escapeHtml(r.employee_name)}</td>
                    <td><span class="badge ${r.status === 'present' ? 'badge-success' : 'badge-danger'}">${escapeHtml(r.status)}</span></td>
                    <td>${r.clock_in || "—"}</td>
                    <td>${r.clock_out || "—"}</td>
                    <td>
                        ${state.permissions.canManageAttendance && !r.clock_in ? `<button class="btn btn-secondary btn-sm" data-clockin="${r.employee_id}">Clock In</button>` : ""}
                        ${state.permissions.canManageAttendance && r.clock_in && !r.clock_out ? `<button class="btn btn-secondary btn-sm" data-clockout="${r.employee_id}">Clock Out</button>` : ""}
                    </td>
                </tr>
            `).join("") : `<tr><td colspan="5" class="empty-hint">No attendance records for today</td></tr>`;

            tbody.querySelectorAll("[data-clockin]").forEach(btn => {
                btn.addEventListener("click", async () => {
                    try {
                        await apiPost(`/units/${unitId}/attendance/clock-in`, { employee_id: btn.dataset.clockin });
                        showToast("Clocked in", "success");
                        loadAttendanceTab(unitId);
                    } catch (e) { /* toast shown */ }
                });
            });
            tbody.querySelectorAll("[data-clockout]").forEach(btn => {
                btn.addEventListener("click", async () => {
                    try {
                        await apiPost(`/units/${unitId}/attendance/clock-out`, { employee_id: btn.dataset.clockout });
                        showToast("Clocked out", "success");
                        loadAttendanceTab(unitId);
                    } catch (e) { /* toast shown */ }
                });
            });
        } catch (e) { /* toast shown */ }
    }

    // ---------------------------------------------------------------
    // INIT
    // ---------------------------------------------------------------
    loadParentView();
}
