/*const searchInput = document.getElementById("searchInput");
searchInput.addEventListener("keyup", () => {
    let filter = searchInput.value.toLowerCase();
    let rows = document.querySelectorAll("#activityTable tr");
    rows.forEach((row) => {
        let text = row.innerText.toLowerCase();
        row.style.display = text.includes(filter) ? "" : "none";
    });
});*/

/*GLOBAL LOCATION STATE*/
let locationMap = null;
let locationMarker = null;
let selectedLatitude = null;
let selectedLongitude = null;
let selectedAddress = "";
let standardMapLayer = null;
let satelliteMapLayer = null;
let activeLocationButton = null
let locationModalPreviousOverflow = null;
let currentLocationPermissionState = "unknown";
let currentLocationPermissionStatus = null;
//let activeLocationButton = null;


function startDashboardEntry() {
    initializeCalendarNotifications();
    initializeBillingCountdown();
    initializeBillingStatusEvents();
    initializeDashboardEntry();
}

if (document.readyState === "loading") {
    document.addEventListener(
        "DOMContentLoaded",
        startDashboardEntry,
        { once: true }
    );
} else {
    startDashboardEntry();
}

function initializeDashboardHome() {
    const moreBtn = document.getElementById("moreBtn");
    const moreMenu = document.querySelector(".more_menu");
    if (moreBtn && moreMenu) {
        moreBtn.onclick = () => moreMenu.classList.toggle("active");
    }

    const moduleGrid = document.getElementById("moduleGrid");
    const scrollLeftButton = document.getElementById("scrollLeft");
    const scrollRightButton = document.getElementById("scrollRight");
    if (moduleGrid && scrollLeftButton) {
        scrollLeftButton.onclick = () => moduleGrid.scrollBy({ left: -320, behavior: "smooth" });
    }
    if (moduleGrid && scrollRightButton) {
        scrollRightButton.onclick = () => moduleGrid.scrollBy({ left: 320, behavior: "smooth" });
    }
}

function initializeCalendarNotifications() {
    const menu = document.getElementById("calendarNotificationMenu");
    const button = document.getElementById("calendarNotificationButton");
    const panel = document.getElementById("calendarNotificationPanel");
    const list = document.getElementById("calendarNotificationList");
    const badge = document.getElementById("calendarNotificationBadge");
    if (!menu || !button || !panel || !list || !badge) return;

    const escape = value => String(value ?? "").replace(/[&<>"']/g, character => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[character]);

    function formatCalendarNotificationDate(value) {
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return "Time to be confirmed";
        return date.toLocaleString(undefined, {
            dateStyle: "medium",
            timeStyle: "short"
        });
    }

    window.refreshCalendarNotifications = async function() {
        try {
            const response = await fetch("/dashboard/api/calendar/notifications", {
                headers: { "X-Requested-With": "XMLHttpRequest" },
                credentials: "same-origin"
            });
            const data = await response.json();
            if (!response.ok || !Array.isArray(data.events)) {
                throw new Error(data.error || "Unable to load upcoming activities.");
            }

            const events = data.events;
            badge.textContent = events.length > 9 ? "9+" : String(events.length);
            badge.hidden = events.length === 0;
            button.setAttribute(
                "aria-label",
                events.length
                    ? `${events.length} upcoming organization activit${events.length === 1 ? "y" : "ies"}`
                    : "No upcoming organization activities"
            );
            list.innerHTML = events.length
                ? events.map(event => `
                    <article class="notification_panel_item">
                        <strong>${escape(event.title)}</strong>
                        <span>${escape(formatCalendarNotificationDate(event.start))}</span>
                        <span>${escape(event.module)}${event.unit ? ` · ${escape(event.unit)}` : ""}</span>
                    </article>
                `).join("")
                : '<p class="notification_panel_empty">No upcoming activities in the next 30 days.</p>';
        } catch (error) {
            console.error("Calendar notifications error:", error);
            badge.hidden = true;
            list.innerHTML = '<p class="notification_panel_empty">Upcoming activities could not be loaded.</p>';
        }
    };

    const refreshCalendarNotifications = window.refreshCalendarNotifications;
    let availabilityRefreshInFlight = false;
    window.refreshCalendarNotifications = async function() {
        if (availabilityRefreshInFlight) return;
        availabilityRefreshInFlight = true;
        await refreshCalendarNotifications();
        try {
            const headers = { "X-Requested-With": "XMLHttpRequest" };
            const [response, connectionsResponse] = await Promise.all([
                fetch("/dashboard/api/property-availability-requests", {
                    headers,
                    credentials: "same-origin"
                }),
                fetch("/dashboard/api/mobile-connection-requests", {
                    headers,
                    credentials: "same-origin"
                })
            ]);
            if (!response.ok) return;
            const data = await response.json();
            const requests = Array.isArray(data.items) ? data.items : [];
            const connectionData = connectionsResponse.ok
                ? await connectionsResponse.json()
                : { items: [] };
            const connectionRequests = Array.isArray(connectionData.items)
                ? connectionData.items
                : [];
            const connectionEvents = Array.isArray(connectionData.events)
                ? connectionData.events
                : [];
            const activities = Array.from(list.querySelectorAll(".notification_panel_item"))
                .map(item => item.outerHTML);
            const requestItems = requests.map(item => `
                <article class="notification_panel_item">
                    <strong>Rental availability requested</strong>
                    <span>${escape(item.requester_name)} · ${escape(item.unit_type)} ${escape(item.unit_number)}</span>
                    <span>${escape(item.property_name)} · ${escape(formatCalendarNotificationDate(item.created_at))}</span>
                    <span>${escape(item.requester_phone)} · ${escape(item.requester_email)}</span>
                    ${item.can_decide ? `
                        <div class="notification_panel_actions">
                            <button type="button" data-availability-decision="available" data-request-id="${escape(item.id)}">Available</button>
                            <button type="button" data-availability-decision="not_available" data-request-id="${escape(item.id)}">Not available</button>
                        </div>
                    ` : ""}
                </article>
            `);
            const connectionItems = connectionRequests.map(item => `
                <article class="notification_panel_item">
                    <strong>Business connection requested</strong>
                    <span>${escape(item.customer_name)} Â· ${escape(formatCalendarNotificationDate(item.created_at))}</span>
                    <span>${escape(item.customer_phone)} Â· ${escape(item.customer_email)}</span>
                    <div class="notification_panel_actions">
                        <button type="button" data-connection-decision="accept" data-request-id="${escape(item.id)}">Accept</button>
                        <button type="button" data-connection-decision="decline" data-request-id="${escape(item.id)}">Decline</button>
                    </div>
                </article>
            `);
            const connectionEventItems = connectionEvents.map(item => {
                const title = item.event_type === "mobile.connection_accepted"
                    ? "Customer connection accepted"
                    : item.event_type === "mobile.connection_declined"
                        ? "Customer connection declined"
                        : "Customer accepted an invitation";
                return `
                    <article class="notification_panel_item">
                        <strong>${escape(title)}</strong>
                        <span>${escape(item.message)}</span>
                        <span>${escape(formatCalendarNotificationDate(item.created_at))}</span>
                    </article>
                `;
            });
            const merged = [...requestItems, ...connectionItems, ...connectionEventItems, ...activities];
            const count = requests.length + connectionRequests.length + connectionEvents.length + activities.length;
            badge.textContent = count > 9 ? "9+" : String(count);
            badge.hidden = count === 0;
            button.setAttribute("aria-label", count ? `${count} notifications` : "No notifications");
            list.innerHTML = merged.length
                ? merged.join("")
                : '<p class="notification_panel_empty">No new notifications.</p>';
        } catch (error) {
            console.error("Property request notifications error:", error);
        } finally {
            availabilityRefreshInFlight = false;
        }
    };

    list.addEventListener("click", async event => {
        const action = event.target.closest(
            "[data-availability-decision], [data-connection-decision]"
        );
        if (!action) return;

        action.disabled = true;
        try {
            const isConnection = action.hasAttribute("data-connection-decision");
            const decision = isConnection
                ? action.dataset.connectionDecision
                : action.dataset.availabilityDecision;
            const path = isConnection
                ? `/dashboard/api/mobile-connection-requests/${encodeURIComponent(action.dataset.requestId)}/decision`
                : `/dashboard/api/property-availability-requests/${encodeURIComponent(action.dataset.requestId)}/decision`;
            const response = await fetch(
                path,
                {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-Requested-With": "XMLHttpRequest"
                    },
                    credentials: "same-origin",
                    body: JSON.stringify({ decision })
                }
            );
            const result = await response.json();
            if (!response.ok) throw new Error(result.error || "The decision could not be saved.");
            await window.refreshCalendarNotifications();
        } catch (error) {
            action.disabled = false;
            action.title = error.message;
            console.error("Rental availability decision failed:", error);
        }
    });

    button.addEventListener("click", () => {
        panel.hidden = !panel.hidden;
        button.setAttribute("aria-expanded", String(!panel.hidden));
    });

    document.addEventListener("click", event => {
        if (!menu.contains(event.target)) {
            panel.hidden = true;
            button.setAttribute("aria-expanded", "false");
        }
    });
    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && !panel.hidden) {
            panel.hidden = true;
            button.setAttribute("aria-expanded", "false");
            button.focus();
        }
    });
    document.getElementById("calendarNotificationOpen")?.addEventListener("click", () => {
        panel.hidden = true;
        button.setAttribute("aria-expanded", "false");
        const calendarLink = document.querySelector('.sidebar_menu a[data-page="calendar"]');
        loadPage("/dashboard/calendar", calendarLink, "calendar");
    });

    window.refreshCalendarNotifications();
    window.setInterval(() => {
        if (document.visibilityState === "visible") {
            window.refreshCalendarNotifications();
        }
    }, 60_000);
}

const sidebar = document.getElementById("sidebar");
const sidebarOverlay = document.getElementById("sidebarOverlay");

function toggleSidebar(){
    const isOpen = sidebar.classList.contains("collapsed");
    if(isOpen){
        closeSidebar();
    }else{
        openSidebar();
    }
}

function openSidebar(){
    sidebar.classList.add("collapsed");
    sidebarOverlay.classList.add("active");
    document.body.classList.add("sidebar-open");
    // Prevent background scrolling
    document.body.style.overflow = "hidden";

}

function closeSidebar(){
    sidebar.classList.remove("collapsed");
    sidebarOverlay.classList.remove("active");
    document.body.classList.remove("sidebar-open");
    // Restore background scrolling
    document.body.style.overflow = "";
}


async function openSettingsSubview(section, options = {}) {
    const destinations = {
        modules: { url: "/dashboard/modules/manage", page: "modules" },
        billing: { url: "/billing/workspace", page: "billing" }
    };
    const destination = destinations[section];
    if (!destination) return;

    let settingsRoot = document.querySelector(".settings_page");
    if (!settingsRoot) {
        await loadPage("/dashboard/settings", null, "settings");
        settingsRoot = document.querySelector(".settings_page");
    }
    if (!settingsRoot) return;

    const panels = settingsRoot.querySelector("#settingsPanels");
    const host = settingsRoot.querySelector("#settingsSubview");
    if (!panels || !host) return;

    clearBillingCountdowns(host);
    settingsRoot.classList.add("settings-has-subview");
    panels.hidden = true;
    host.hidden = false;
    host.dataset.view = section;
    host.innerHTML = '<div class="settings-subview-loading" role="status">Loading…</div>';
    settingsRoot.querySelectorAll(".settings_nav_item").forEach(item => {
        item.classList.toggle("active", item.dataset.settings === section);
    });

    const saveButton = settingsRoot.querySelector("#saveSettings");
    if (saveButton) saveButton.hidden = true;

    try {
        const response = await fetch(destination.url, {
            headers: { "X-Requested-With": "XMLHttpRequest" }
        });
        if (!response.ok) throw new Error(`Unable to load ${section}.`);
        const html = await response.text();
        host.innerHTML = html;
        initializePage(destination.page);
        if (section === "billing" && options.view === "history") {
            host.querySelector("[data-billing-open-history]")?.click();
        }
    } catch (error) {
        host.innerHTML = `
            <div class="settings-subview-error" role="alert">
                <p></p>
            </div>`;
        host.querySelector("p").textContent = error.message;
    }
}

function showSettingsPanel(section) {
    const settingsRoot = document.querySelector(".settings_page");
    if (!settingsRoot) return;
    const panels = settingsRoot.querySelector("#settingsPanels");
    const host = settingsRoot.querySelector("#settingsSubview");
    if (!panels || !host) return;

    clearBillingCountdowns(host);
    host.hidden = true;
    host.innerHTML = "";
    delete host.dataset.view;
    panels.hidden = false;
    settingsRoot.classList.remove("settings-has-subview");

    const saveButton = settingsRoot.querySelector("#saveSettings");
    if (saveButton) saveButton.hidden = false;
    settingsRoot.querySelectorAll(".settings_nav_item").forEach(item => {
        item.classList.toggle("active", item.dataset.settings === section);
    });
    settingsRoot.querySelectorAll(".settings_panel").forEach(panel => {
        panel.classList.toggle("active", panel.dataset.panel === section);
    });
}

async function openModuleMarketplace() {
    if (document.querySelector(".settings_page")) {
        await openSettingsSubview("modules");
        return;
    }
    if (document.getElementById("workspaceBillingPage")) {
        await refreshSettingsSubview("modules");
        return;
    }
    await openSettingsSubview("modules");
}

async function openBillingAvailableModules() {
    const main = document.getElementById("mainContent");
    if (!main) return;

    let dialog = main.querySelector("#billingAvailableModulesDialog");
    if (!dialog) {
        dialog = document.createElement("dialog");
        dialog.id = "billingAvailableModulesDialog";
        dialog.className = "billing-modules-dialog";
        dialog.setAttribute("aria-labelledby", "billingAvailableModulesTitle");
        dialog.innerHTML = `
            <header class="billing-modules-dialog-header">
                <div>
                    <p class="billing-modules-dialog-eyebrow">UOMS workspace</p>
                    <h2 id="billingAvailableModulesTitle">Available business modules</h2>
                    <p>Review module descriptions and add modules here without leaving this page.</p>
                </div>
                <button type="button" class="billing-modules-dialog-close" aria-label="Close available modules">&times;</button>
            </header>
            <p class="billing-modules-dialog-feedback" role="status" aria-live="polite" hidden></p>
            <div class="billing-modules-dialog-list" role="list" aria-live="polite"></div>
        `;
        main.append(dialog);
        dialog.querySelector(".billing-modules-dialog-close").addEventListener("click", () => dialog.close());
        dialog.addEventListener("click", event => {
            if (event.target === dialog) dialog.close();
        });
    }

    if (!dialog.open) dialog.showModal();
    const list = dialog.querySelector(".billing-modules-dialog-list");
    const feedback = dialog.querySelector(".billing-modules-dialog-feedback");
    list.textContent = "Loading available modules…";
    if (feedback) feedback.hidden = true;

    const renderModules = (catalog, message = "") => {
        const modules = (Array.isArray(catalog) ? catalog : []).filter(module => module.available);
        list.replaceChildren();
        if (feedback) {
            feedback.textContent = message;
            feedback.dataset.error = "false";
            feedback.hidden = !message;
        }
        if (!modules.length) {
            list.textContent = "There are no additional business modules available in this release.";
            return;
        }

        modules.forEach(module => {
            const card = document.createElement("article");
            card.className = "billing-modules-dialog-card";
            card.setAttribute("role", "listitem");
            const icon = document.createElement("span");
            icon.className = "billing-modules-dialog-icon";
            const glyph = document.createElement("i");
            glyph.className = `fa-solid ${module.icon || "fa-cubes"}`;
            glyph.setAttribute("aria-hidden", "true");
            icon.append(glyph);

            const copy = document.createElement("div");
            copy.className = "billing-modules-dialog-copy";
            const heading = document.createElement("h3");
            heading.textContent = module.name || "Business module";
            const description = document.createElement("p");
            description.textContent = module.description || "Manage this area of your workspace with UOMS.";
            copy.append(heading, description);

            const actions = document.createElement("div");
            actions.className = "billing-modules-dialog-actions";
            const status = document.createElement("span");
            const stateLabel = module.suspended
                ? "Suspended"
                : module.accessible
                    ? "Enabled and paid"
                    : module.enabled
                        ? (module.paid ? "Paid; workspace plan required" : "Payment required")
                        : module.enrollment_status
                            ? module.enrollment_status
                            : "Available";
            status.className = `billing-modules-dialog-status${module.accessible ? " is-enabled" : ""}`;
            status.textContent = stateLabel;
            actions.append(status);

            if (!module.enabled) {
                const action = module.enrollment_status ? "unsuspend" : "add";
                const addButton = document.createElement("button");
                addButton.type = "button";
                addButton.className = "billing-modules-dialog-add";
                addButton.textContent = action === "unsuspend" ? "Restore to workspace" : "Add to workspace";
                addButton.addEventListener("click", async () => {
                    const confirmation = action === "unsuspend"
                        ? `Restore ${module.name} to the workspace?`
                        : `Add ${module.name} to the workspace?`;
                    if (!window.confirm(confirmation)) return;

                    const originalText = addButton.textContent;
                    addButton.disabled = true;
                    addButton.textContent = "Adding…";
                    if (feedback) feedback.hidden = true;
                    try {
                        const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content;
                        const addResponse = await fetch(`/dashboard/modules/api/${encodeURIComponent(module.id)}`, {
                            method: "POST",
                            credentials: "same-origin",
                            headers: Object.assign(
                                { "Content-Type": "application/json", Accept: "application/json" },
                                csrfToken ? { "X-CSRFToken": csrfToken } : {}
                            ),
                            body: JSON.stringify({ action })
                        });
                        const addResult = await addResponse.json();
                        if (!addResponse.ok || addResult.status !== "success") {
                            throw new Error(addResult.message || "This module could not be added.");
                        }
                        if (addResult.data.management_scope) {
                            main.dataset.managementScope = addResult.data.management_scope;
                        }
                        if (main.querySelector("#workspaceBillingPage")) {
                            dialog.close();
                            await refreshSettingsSubview("billing");
                            return;
                        }
                        renderModules(addResult.data.modules, addResult.message || `${module.name} added to the workspace.`);
                    } catch (error) {
                        if (feedback) {
                            feedback.textContent = error.message || "This module could not be added.";
                            feedback.dataset.error = "true";
                            feedback.hidden = false;
                        }
                        addButton.disabled = false;
                        addButton.textContent = originalText;
                    }
                });
                actions.append(addButton);
            }

            card.append(icon, copy, actions);
            list.append(card);
        });
    };

    try {
        const response = await fetch("/dashboard/modules/api", {
            cache: "no-store",
            credentials: "same-origin",
            headers: { "X-Requested-With": "XMLHttpRequest", Accept: "application/json" }
        });
        const responseText = await response.text();
        let result = {};
        try { result = responseText ? JSON.parse(responseText) : {}; } catch (_) {
            throw new Error("The module service returned an unreadable response. Please try again.");
        }
        if (!response.ok || result.status !== "success") {
            throw new Error(result.message || "Available modules could not be loaded.");
        }

        renderModules(result.data);
    } catch (error) {
        list.textContent = error.message || "Available modules could not be loaded. Try again.";
    }
}

function openWorkspaceBilling() {
    const modulesDialog = document.getElementById("billingAvailableModulesDialog");
    if (modulesDialog?.open) modulesDialog.close();
    if (typeof window.openOrganizationBilling === "function") {
        window.openOrganizationBilling();
    } else {
        showBillingConfigurationRequiredSnackbar();
    }
}

function openWorkspaceBillingPage() {
    const modulesDialog = document.getElementById("billingAvailableModulesDialog");
    if (modulesDialog?.open) modulesDialog.close();
    if (document.querySelector(".settings_page")) {
        return refreshSettingsSubview("billing");
    }
    return loadPage("/billing/workspace", null, "billing");
}

function refreshSettingsSubview(section) {
    if (document.querySelector(".settings_page")) {
        return openSettingsSubview(section);
    }
    const destination = section === "modules"
        ? { url: "/dashboard/modules/manage", page: "modules" }
        : { url: "/billing/workspace", page: "billing" };
    return loadPage(destination.url, null, destination.page);
}

function initializeBillingCountdown() {
    const countdowns = document.querySelectorAll(
        "[data-billing-countdown-end], [data-countdown-end]"
    );
    if (!countdowns.length) return;

    countdowns.forEach(node => {
        if (node.dataset.countdownInitialized === "true") return;
        node.dataset.countdownInitialized = "true";
        const output = node.id === "workspaceBillingTopbarCountdown"
            ? node
            : node.querySelector("#workspaceBillingPageCountdownValue");
        if (!output) return;

        const endAt = node.dataset.billingCountdownEnd || node.dataset.countdownEnd;
        if (!endAt) {
            if (node.dataset.billingStatus === "payment_required") {
                output.textContent = "Payment required";
            }
            return;
        }

        const endTime = new Date(endAt.endsWith("Z") ? endAt : endAt + "Z").getTime();
        if (!Number.isFinite(endTime)) {
            output.textContent = "Time unavailable";
            return;
        }
        const update = () => {
            const remaining = Math.max(0, Math.floor((endTime - Date.now()) / 1000));
            const days = Math.floor(remaining / 86400);
            const hours = Math.floor((remaining % 86400) / 3600);
            const minutes = Math.floor((remaining % 3600) / 60);
            output.textContent = remaining
                ? `${days}d ${hours}h ${minutes}m`
                : "Payment required";
            if (!remaining) {
                if (node.dataset.billingStatus) node.dataset.billingStatus = "payment_required";
                if (node.id === "workspaceBillingTopbarCountdown") {
                    const main = document.getElementById("mainContent");
                    const wasAlreadyLocked = main?.dataset.billingRequired === "true";
                    if (main) main.dataset.billingRequired = "true";
                    applyBillingNavigationGate();
                    if (!wasAlreadyLocked) window.location.replace("/dashboard");
                }
                return false;
            }
            return true;
        };
        update();
        const timer = window.setInterval(() => {
            if (!update()) window.clearInterval(timer);
        }, 60000);
        node.dataset.countdownTimer = String(timer);
    });
}

function clearBillingCountdowns(container) {
    if (!container) return;
    container.querySelectorAll("[data-countdown-timer]").forEach(node => {
        const timer = Number(node.dataset.countdownTimer);
        if (timer) window.clearInterval(timer);
        delete node.dataset.countdownTimer;
    });
}

function updateTopbarBillingCountdown(endsAt, status) {
    const timer = document.getElementById("workspaceBillingTopbarCountdown");
    const main = document.getElementById("mainContent");
    if (timer) {
        const previousTimer = Number(timer.dataset.countdownTimer);
        if (previousTimer) window.clearInterval(previousTimer);
        timer.dataset.billingCountdownEnd = endsAt || "";
        timer.dataset.billingStatus = status || "payment_required";
        timer.dataset.countdownInitialized = "false";
        timer.textContent = endsAt ? "Calculating…" : "Payment required";
        initializeBillingCountdown();
    }
    if (main) {
        main.dataset.billingRequired = status === "payment_required" ? "true" : "false";
        applyBillingNavigationGate();
    }
}

function initializeBillingStatusEvents() {
    if (window.__uomsBillingStatusEventsInitialized) return;
    window.__uomsBillingStatusEventsInitialized = true;
    document.addEventListener("uoms:subscription-plan-selected", event => {
        const selected = event.detail && event.detail.response;
        if (selected && selected.first_access) {
            updateTopbarBillingCountdown(selected.trial_ends_at, selected.status);
        }
    });
}

function initializeWorkspaceBillingPage() {
    const root = document.getElementById("workspaceBillingPage");
    if (!root || root.dataset.initialized === "true") return;
    root.dataset.initialized = "true";
    initializeBillingCountdown();

    root.querySelector("[data-billing-return-lockout]")?.addEventListener("click", () => {
        window.location.replace("/dashboard");
    });

    const overview = document.getElementById("workspaceBillingOverview");
    const history = document.getElementById("workspaceBillingHistory");
    root.querySelector("[data-billing-open-history]")?.addEventListener("click", () => {
        if (overview) overview.hidden = true;
        if (history) history.hidden = false;
    });
    root.querySelector("[data-billing-back-overview]")?.addEventListener("click", () => {
        if (history) history.hidden = true;
        if (overview) overview.hidden = false;
    });

    const paymentDialog = document.getElementById("workspaceBillingPaymentDialog");
    const openPayment = document.getElementById("workspaceBillingOpenPayment");
    openPayment?.addEventListener("click", () => paymentDialog?.showModal());
    paymentDialog?.querySelector("[data-billing-dialog-close]")?.addEventListener("click", () => {
        paymentDialog.close();
    });
    paymentDialog?.addEventListener("click", event => {
        if (event.target === paymentDialog) paymentDialog.close();
    });

    const choosePlan = document.getElementById("workspaceBillingPlanButton");
    if (choosePlan) choosePlan.addEventListener("click", () => {
        if (typeof window.openOrganizationBilling === "function") {
            window.openOrganizationBilling();
        } else {
            window.alert("Workspace plan selection is unavailable. Reload the page and try again.");
        }
    });

    const form = document.getElementById("workspaceBillingPaymentForm");
    if (form) {
        const amountInput = document.getElementById("workspaceBillingAmount");
        const includePlan = document.getElementById("workspaceBillingIncludePlan");
        const moduleChoices = Array.from(form.querySelectorAll(".workspaceBillingModuleChoice"));
        const selectedItems = document.getElementById("workspaceBillingSelectedItems");
        const quoteAmount = document.getElementById("workspaceBillingQuoteAmount");
        const intervalChoices = Array.from(form.querySelectorAll("input[name='billing_interval']"));
        const workspaceInterval = root.dataset.workspaceInterval === "yearly" ? "yearly" : "monthly";
        const formatCurrency = value => "KSh " + (Number(value) || 0).toLocaleString(undefined, {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2
        });
        let quoteSequence = 0;
        let currentQuote = 0;
        let quoteError = "";

        function syncBillingIntervals() {
            const canChooseNewInterval = !!includePlan?.checked;
            intervalChoices.forEach(choice => {
                const locked = !canChooseNewInterval && choice.value !== workspaceInterval;
                choice.disabled = locked;
                choice.closest("label")?.classList.toggle("is-locked", locked);
            });
            if (!canChooseNewInterval) {
                const currentInterval = intervalChoices.find(choice => choice.value === workspaceInterval);
                if (currentInterval) currentInterval.checked = true;
            }
        }

        async function recalculateCheckout() {
            syncBillingIntervals();
            const workspaceEnd = Date.parse(root.dataset.workspaceEnd || "");
            moduleChoices.forEach(choice => {
                const moduleEnd = Date.parse(choice.dataset.paidThrough || "");
                const alreadyCovered = Number.isFinite(moduleEnd) && Number.isFinite(workspaceEnd) && moduleEnd >= workspaceEnd;
                choice.disabled = choice.dataset.selectable !== "true" || (alreadyCovered && !includePlan?.checked);
                if (choice.disabled) choice.checked = false;
            });
            const items = [];
            if (includePlan?.checked) {
                items.push("Workspace plan");
            }
            moduleChoices.forEach(choice => {
                if (choice.checked) {
                    items.push(choice.dataset.name || "Business module");
                }
            });
            selectedItems.textContent = items.length ? items.join(", ") : "None selected";
            const sequence = ++quoteSequence;
            currentQuote = 0;
            amountInput.value = "";
            quoteAmount.textContent = formatCurrency(0);
            const feedback = document.getElementById("workspaceBillingFeedback");
            if (feedback) {
                feedback.hidden = true;
                feedback.classList.remove("is-success");
            }
            form.querySelectorAll("[data-module-price]").forEach(label => { label.textContent = formatCurrency(0); });
            const planPriceLabel = form.querySelector("[data-plan-price]");
            if (planPriceLabel) planPriceLabel.textContent = formatCurrency(0);
            const payButton = document.getElementById("workspaceBillingPayButton");
            if (payButton) payButton.disabled = true;
            if (!items.length) {
                quoteError = "";
                if (feedback) feedback.hidden = true;
                return;
            }

            const params = new URLSearchParams();
            params.set("interval", intervalChoices.find(input => input.checked)?.value || "monthly");
            params.set("include_plan", includePlan?.checked ? "true" : "false");
            moduleChoices.filter(choice => choice.checked).forEach(choice => params.append("module_ids", choice.value));
            try {
                const response = await fetch(`/billing/quote?${params.toString()}`, {
                    credentials: "same-origin",
                    headers: { "X-Requested-With": "XMLHttpRequest", Accept: "application/json" },
                    cache: "no-store"
                });
                const result = await response.json();
                if (sequence !== quoteSequence) return;
                if (!response.ok || result.status !== "success") {
                    throw new Error(result.message || "The billing amount could not be calculated.");
                }
                currentQuote = Number(result.data.amount) || 0;
                quoteError = "";
                amountInput.value = currentQuote.toFixed(2);
                quoteAmount.textContent = formatCurrency(currentQuote);
                if (planPriceLabel) planPriceLabel.textContent = formatCurrency(result.data.plan_amount);
                const moduleAmounts = new Map((result.data.modules || []).map(row => [String(row.id), Number(row.amount) || 0]));
                moduleChoices.forEach(choice => {
                    const label = choice.closest(".workspace-billing-checkout-item")?.querySelector("[data-module-price]");
                    if (label) label.textContent = formatCurrency(moduleAmounts.get(String(choice.value)) || 0);
                });
                if (payButton) payButton.disabled = currentQuote <= 0;
                if (feedback) feedback.hidden = true;
            } catch (error) {
                if (sequence !== quoteSequence) return;
                quoteError = error.message || "The billing amount could not be calculated.";
                if (feedback) {
                    feedback.textContent = quoteError;
                    feedback.classList.remove("is-success");
                    feedback.hidden = false;
                }
            }
        }

        includePlan?.addEventListener("change", recalculateCheckout);
        moduleChoices.forEach(choice => choice.addEventListener("change", recalculateCheckout));
        intervalChoices.forEach(choice => choice.addEventListener("change", recalculateCheckout));
        recalculateCheckout();

        const alternatePhone = document.getElementById("workspaceBillingAlternatePhone");
        const phoneChoices = Array.from(form.querySelectorAll("input[name='billing_phone_choice']"));
        function syncPaymentPhoneChoice() {
            if (!alternatePhone) return;
            const choice = phoneChoices.find(input => input.checked)?.value || "other";
            alternatePhone.hidden = choice !== "other";
            alternatePhone.required = choice === "other";
        }
        phoneChoices.forEach(input => input.addEventListener("change", syncPaymentPhoneChoice));
        syncPaymentPhoneChoice();

        async function waitForWorkspacePayment(attemptId) {
            const deadline = Date.now() + 120000;
            const terminal = new Set(["posted", "paid_unposted", "failed", "cancelled", "rejected_mismatch", "request_unknown"]);
            while (Date.now() < deadline) {
                await new Promise(resolve => window.setTimeout(resolve, 2500));
                const response = await fetch(`/billing/stk-attempt/${encodeURIComponent(attemptId)}`, {
                    credentials: "same-origin",
                    headers: { "X-Requested-With": "XMLHttpRequest", Accept: "application/json" },
                    cache: "no-store"
                });
                const result = await response.json();
                if (!response.ok || result.status !== "success") {
                    throw new Error(result.message || "The M-PESA payment status could not be checked.");
                }
                const data = result.data || {};
                if (terminal.has(data.attempt_status)) return data;
            }
            return { attempt_status: "pending", message: "The payment is still pending. You can leave this window open while M-PESA confirms it." };
        }

        form.addEventListener("submit", async event => {
            event.preventDefault();
            const button = document.getElementById("workspaceBillingPayButton");
            const feedback = document.getElementById("workspaceBillingFeedback");
            const original = button.innerHTML;
            const registeredPhone = form.querySelector("input[name='billing_phone_choice'][value='registered']");
            const chosenPhone = registeredPhone?.checked
                ? registeredPhone.parentElement.textContent.replace("Use registered number", "").trim()
                : alternatePhone?.value.trim();
            const body = {
                include_plan: !!includePlan?.checked,
                billing_interval: intervalChoices.find(input => input.checked)?.value || "monthly",
                module_ids: moduleChoices.filter(choice => choice.checked).map(choice => Number(choice.value)),
                phone: chosenPhone
            };
            if (!body.include_plan && !body.module_ids.length) {
                feedback.textContent = "Select the workspace plan or at least one module to pay for.";
                feedback.hidden = false;
                return;
            }
            if (!chosenPhone) {
                feedback.textContent = "Choose or enter the phone number for the M-PESA prompt.";
                feedback.hidden = false;
                return;
            }
            if (!/^\+?[0-9][0-9\s().-]{5,18}$/.test(chosenPhone)) {
                feedback.textContent = "Enter a valid payment phone number.";
                feedback.hidden = false;
                return;
            }
            if (!intervalChoices.some(input => input.checked && ["monthly", "yearly"].includes(input.value))) {
                feedback.textContent = "Choose monthly or yearly billing.";
                feedback.hidden = false;
                return;
            }
            if (quoteError || !currentQuote) {
                feedback.textContent = quoteError || "Choose a billing item to calculate the exact amount due.";
                feedback.hidden = false;
                return;
            }

            const signature = JSON.stringify(body);
            if (form.dataset.paymentSignature !== signature) {
                form.dataset.paymentSignature = signature;
                form.dataset.paymentRequestId = window.crypto?.randomUUID
                    ? window.crypto.randomUUID()
                    : "pay-" + Date.now() + "-" + Math.random().toString(36).slice(2, 12);
            }
            body.request_id = form.dataset.paymentRequestId;
            button.disabled = true;
            button.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Processing...';
            feedback.hidden = true;
            try {
                const response = await fetch("/billing/pay", {
                    method: "POST",
                    credentials: "same-origin",
                    headers: {
                        "Content-Type": "application/json",
                        "X-Requested-With": "XMLHttpRequest"
                    },
                    body: JSON.stringify(body)
                });
                const responseText = await response.text();
                let result;
                try {
                    result = responseText ? JSON.parse(responseText) : {};
                } catch (_) {
                    throw new Error("The billing server returned an unreadable response. Please try again.");
                }
                if (!response.ok || result.status !== "success") {
                    throw new Error(result.message || "The M-PESA prompt could not be started.");
                }
                let paymentData = result.data || {};
                if (paymentData.attempt_id) {
                    button.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Waiting for M-PESA...';
                    feedback.textContent = `${result.message || "Check your phone and complete the M-PESA prompt."} Waiting for confirmation...`;
                    feedback.hidden = false;
                    paymentData = await waitForWorkspacePayment(paymentData.attempt_id);
                    if (paymentData.attempt_status !== "posted") {
                        feedback.textContent = paymentData.message || "The payment is still pending. Check the billing page again shortly.";
                        feedback.classList.remove("is-success");
                        feedback.hidden = false;
                        return;
                    }
                }
                if (paymentData.paid_through) {
                    updateTopbarBillingCountdown(paymentData.paid_through, "active");
                }
                const amountPaid = paymentData.payment?.amount;
                feedback.textContent = amountPaid
                    ? `M-PESA payment confirmed: ${formatCurrency(amountPaid)}.`
                    : "M-PESA payment confirmed. Workspace access is updated.";
                feedback.classList.add("is-success");
                feedback.hidden = false;
                paymentDialog?.close();
                window.setTimeout(() => refreshSettingsSubview("billing"), 900);
            } catch (error) {
                feedback.textContent = error.message;
                feedback.classList.remove("is-success");
                feedback.hidden = false;
            } finally {
                button.disabled = false;
                button.innerHTML = original;
                recalculateCheckout();
            }
        });
    }

    if (!window.__uomsBillingPageEventsInitialized) {
        window.__uomsBillingPageEventsInitialized = true;
        document.addEventListener("uoms:subscription-plan-selected", event => {
            const selected = event.detail && event.detail.response;
            if (selected && document.getElementById("workspaceBillingPage")) {
                window.setTimeout(() => refreshSettingsSubview("billing"), 250);
            }
        });
    }
}

function formatBillingTime(seconds) {
    const remaining = Math.max(0, Number(seconds) || 0);
    return `${Math.floor(remaining / 86400)}d ${Math.floor((remaining % 86400) / 3600)}h`;
}

window.handleOperatingUnitLimit = function (errorData) {
    if (!errorData || errorData.code !== "operating_unit_limit_reached") return false;
    const message = `${errorData.message || "The workspace has reached its operating-unit limit."} No unit was created. A higher-capacity plan and confirmed payment are required before retrying.`;
    if (window.confirm(`${message} Would you like to review workspace plans?`)) {
        if (typeof window.openOrganizationBilling === "function") {
            window.openOrganizationBilling();
        } else {
            window.alert("Workspace plan selection is unavailable. Reload the page and try again. No unit was created.");
        }
    }
    return true;
};



/* ==========================================
        CLOSE WHEN OVERLAY IS CLICKED
========================================== */
sidebarOverlay.addEventListener("click", closeSidebar);

function quickAction(action){
    switch(action){
        case "new":
            console.log("Create new record");
            break;

        case "search":
            console.log("Search records");
            break;
        case "activity":
            console.log("Recent activity");
            break;
        case "report":
            console.log("Generate report");
            break;
        case "import":
            console.log("Import data");
            break;

        case "settings":
            console.log("Workspace settings");
            break;

        default:
            console.log(action);

    }

}

function logoutUser() {
    window.location.replace("/logout");
}

const mainContent = document.getElementById("mainContent");
const navigationLinks = document.querySelectorAll(".sidebar_menu a[data-page]");
const systemBreadcrumb = document.getElementById("systemBreadcrumb");
const systemBreadcrumbTitle = document.getElementById("systemBreadcrumbTitle");
const profileDropdown = document.querySelector(".profile_dropdown");
const profileMenuButton = document.getElementById("profileMenuButton");
const userProfile = document.querySelector("#profileMenu a[data-page='profile']");
const billingGatedControls = [
    ".sidebar_menu a[data-page]",
    ".topbar button:not(#workspaceBillingTopbarButton):not(#toggleSidebar):not(#profileMenuButton)",
    ".topbar a[href]:not([href='/logout'])",
    ".topbar input",
    ".topbar select",
].join(",");
let billingRequiredSnackbarTimer = null;

const systemPageLabels = {
    overview: "Overview",
    analytics: "Analytics",
    reports: "Reports",
    people: "People",
    finances: "Finance",
    calendar: "Calendar",
    settings: "Settings",
    profile: "Profile",
    billing: "Billing",
};
const peoplePageLabels = {
    users: "Users",
    employees: "Employees",
    suppliers: "Suppliers",
    customers: "Customers",
};

function renderSystemBreadcrumb(items) {
    if (!systemBreadcrumb || !items.length) return;
    const current = items[items.length - 1];
    if (systemBreadcrumbTitle) systemBreadcrumbTitle.textContent = current.label;
    systemBreadcrumb.replaceChildren();

    items.forEach((item, index) => {
        if (index > 0) {
            const separator = document.createElement("i");
            separator.className = "fa-solid fa-chevron-right breadcrumb-separator";
            separator.setAttribute("aria-hidden", "true");
            systemBreadcrumb.append(separator);
        }

        if (item.current && item.page !== "home") {
            const label = document.createElement("span");
            label.textContent = item.label;
            label.setAttribute("aria-current", "page");
            systemBreadcrumb.append(label);
            return;
        }

        const link = document.createElement("a");
        link.href = item.href;
        link.dataset.breadcrumbPage = item.page;
        if (item.current) link.setAttribute("aria-current", "page");
        if (item.page === "home") {
            const homeIcon = document.createElement("i");
            homeIcon.className = "fa-solid fa-house";
            homeIcon.setAttribute("aria-hidden", "true");
            link.append(homeIcon);
        }
        const label = document.createElement("span");
        label.textContent = item.label;
        link.append(label);
        systemBreadcrumb.append(link);
    });
}

function updateSystemBreadcrumb(page, clickedLink = null) {
    const homeItem = { label: "Dashboard", href: "/dashboard", page: "home" };
    if (page === "home") {
        renderSystemBreadcrumb([{ ...homeItem, current: true }]);
        return;
    }

    if (peoplePageLabels[page]) {
        const peopleLink = Array.from(navigationLinks).find(link => link.dataset.page === "people");
        renderSystemBreadcrumb([
            homeItem,
            {
                label: "People",
                href: peopleLink?.getAttribute("href") || "/dashboard/people",
                page: "people",
            },
            { label: peoplePageLabels[page], current: true },
        ]);
        return;
    }

    const isSidebarNavigation = Array.from(navigationLinks).includes(clickedLink);
    if (page === "people" || isSidebarNavigation || page === "profile" || page === "billing") {
        const linkLabel = clickedLink?.querySelector("span")?.textContent.trim();
        const label = systemPageLabels[page] || linkLabel || "Page";
        renderSystemBreadcrumb([
            homeItem,
            { label, current: true },
        ]);
    }
}

systemBreadcrumb?.addEventListener("click", event => {
    const link = event.target instanceof Element
        ? event.target.closest("a[data-breadcrumb-page]")
        : null;
    if (!link) return;
    event.preventDefault();
    loadPage(link.href, null, link.dataset.breadcrumbPage);
});

updateSystemBreadcrumb("home");

function showBillingConfigurationRequiredSnackbar() {
    let snackbar = document.getElementById("billingConfigurationRequiredSnackbar");
    if (!snackbar) {
        snackbar = document.createElement("div");
        snackbar.id = "billingConfigurationRequiredSnackbar";
        snackbar.className = "billing-setup-snackbar";
        snackbar.setAttribute("role", "status");
        snackbar.setAttribute("aria-live", "polite");
        document.body.append(snackbar);
    }
    snackbar.textContent = "Billing configuration required.";
    snackbar.classList.add("is-visible");
    window.clearTimeout(billingRequiredSnackbarTimer);
    billingRequiredSnackbarTimer = window.setTimeout(() => {
        snackbar.classList.remove("is-visible");
    }, 3200);
}

function applyBillingNavigationGate() {
    const required = mainContent?.dataset.billingRequired === "true";
    document.body.classList.toggle("billing-configuration-required", required);
}

document.addEventListener("click", event => {
    if (mainContent?.dataset.billingRequired !== "true") return;
    const target = event.target instanceof Element ? event.target : null;
    const blockedControl = target?.closest(billingGatedControls);
    if (!blockedControl) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    showBillingConfigurationRequiredSnackbar();
}, true);

document.addEventListener("submit", async event => {
    const form = event.target instanceof HTMLFormElement
        ? event.target.closest("[data-billing-support-form]")
        : null;
    if (!form) return;
    event.preventDefault();
    const button = form.querySelector("button[type='submit']");
    const feedback = form.querySelector(".workspace-billing-support-feedback");
    const message = form.querySelector("textarea[name='message']")?.value.trim() || "";
    if (button) button.disabled = true;
    if (feedback) {
        feedback.hidden = true;
        feedback.textContent = "";
    }
    try {
        const response = await fetch("/billing/support/request", {
            method: "POST",
            credentials: "same-origin",
            headers: {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-Requested-With": "XMLHttpRequest"
            },
            body: JSON.stringify({ message })
        });
        const responseText = await response.text();
        let result = {};
        try { result = responseText ? JSON.parse(responseText) : {}; } catch (_) {
            throw new Error("Support returned an unreadable response. Please try again.");
        }
        if (!response.ok || result.status !== "success") {
            throw new Error(result.message || "Support could not save your request.");
        }
        form.reset();
        if (feedback) {
            feedback.textContent = result.message;
            feedback.hidden = false;
        }
    } catch (error) {
        if (feedback) {
            feedback.textContent = error.message || "Support could not save your request. Please try again.";
            feedback.hidden = false;
        }
    } finally {
        if (button) button.disabled = false;
    }
});

applyBillingNavigationGate();

function setActiveSidebarPage(page) {
    const activeLink = Array.from(navigationLinks).find(link => link.dataset.page === page)
        || Array.from(navigationLinks).find(link => link.dataset.page === "home");
    if (!activeLink) return;
    navigationLinks.forEach(link => {
        link.parentElement.classList.toggle("active", link === activeLink);
    });
}

profileMenuButton.addEventListener("click", function() {
    const isOpen = profileDropdown.classList.toggle("is-open");
    this.setAttribute("aria-expanded", String(isOpen));
});

userProfile.addEventListener("click", function(event) {
    event.preventDefault();
    profileDropdown.classList.remove("is-open");
    profileMenuButton.setAttribute("aria-expanded", "false");
    loadPage(this.getAttribute("href"), this);
});

document.addEventListener("click", function(event) {
    if (!profileDropdown.contains(event.target)) {
        profileDropdown.classList.remove("is-open");
        profileMenuButton.setAttribute("aria-expanded", "false");
    }
});

profileDropdown.addEventListener("keydown", function(event) {
    if (event.key === "Escape") {
        profileDropdown.classList.remove("is-open");
        profileMenuButton.setAttribute("aria-expanded", "false");
        profileMenuButton.focus();
    }
});

navigationLinks.forEach(link => {
    link.addEventListener("click", function(event) {
        event.preventDefault();
        const url = this.getAttribute("href");
        loadPage(url, this);
    });
});


async function loadPage(url, clickedLink = null, pageOverride = null) {
    //console.log("from loadPage", url, clickedLink)
    const page = pageOverride || clickedLink?.dataset?.page;

    if (page && page === "home") {
      updateSystemBreadcrumb("home", clickedLink);
      if (mainContent.dataset.dashboardView === "multi_domain" &&
          mainContent.dataset.billingRequired !== "true") {
        loadDashboardHome();
      } else {
        window.location.reload();
      }
      return
    }

    try {
        mainContent.classList.add("loading");

        const response = await fetch(url, {
            headers: {
                "X-Requested-With": "XMLHttpRequest"
            }
        });

        if (!response.ok) {
            const responseText = await response.text();
            let errorData = {};
            try { errorData = responseText ? JSON.parse(responseText) : {}; } catch (_) {}
            if (response.status === 402 && errorData.code === "organization_subscription_required") {
                window.location.replace(errorData.redirect_url || "/dashboard");
                return;
            }
            throw new Error(errorData.message || `HTTP error: ${response.status}`);
        }

        const html = await response.text();
        clearBillingCountdowns(mainContent);
        mainContent.innerHTML = html;
        updateSystemBreadcrumb(page, clickedLink);

        // Change the sidebar only for an actual sidebar click. Page fragments
        // such as Employees and Suppliers may be opened from inside People;
        // their page override must not reset the user's current section.
        if (clickedLink && clickedLink.closest("ul")) {
            setActiveSidebarPage(clickedLink.dataset.page);
        }
        
        mainContent.classList.remove("loading");

        if (page) {
            initializePage(page);
        }

    } catch (error) {

        console.error("Failed to load page:", error);

        if (page === "billing" && mainContent.dataset.billingRequired === "true") {
            mainContent.classList.remove("loading");
            showBillingConfigurationRequiredSnackbar();
            return;
        }

        mainContent.innerHTML = `
            <div class="page_error">
                <i class="fa-solid fa-triangle-exclamation"></i>
                <h2>Unable to load this page</h2>
                <p>Please try again.</p>
            </div>
        `;

        mainContent.classList.remove("loading");
    }

    /*finally{
        history.pushState({ url }, "", url);
        window.addEventListener("popstate", function () {
            const url = window.location.pathname;
            loadPage(url);
        });
    }*/
}

function inviteUser(){
    const usersLink = document.querySelector('.sidebar_menu a[data-page="users"]');
    if(usersLink){
        usersLink.click();
    }

}

function initializePage(page) {
    if (page === "settings") {
        initializeSettings();
        return
    }

    if (page === "modules") {
        initializeWorkspaceModules();
        return
    }

    if (page === "billing") {
        initializeWorkspaceBillingPage();
        return
    }

    if (page === "profile"){
        initializeProfile();
        return
    }

    if (page === "employees") {
        initializeEmployees();
        return
    }

    if (page === "analytics") {
        initializeAnalytics();
        return
    }

    if (page === "overview"){
        initializeModulesOverview();
        return
    }

    if (page === "people"){
        initializePeople();
        return
    }

    if (page === "finances"){
        initializeFinance();
        return
    }

    if (page === "calendar"){
        initializeCalendar();
        return
    }

    if (page === "reports"){
        initializeReports();
        return
    }

    if (page === "real-estate") {
        initializeRealEstate();
        return
    }

    if (page === "construction"){
        const constructionRoot = mainContent.querySelector('[data-module="construction"]');
        initializeConstruction(constructionRoot || undefined);
        return
    }

    if (page === "retail"){
        initializeRetail();
        return
    }

    if (page === "users"){
        initializeUsers();
        return
    }

    if (page === "customers"){
      initializeCustomers()
      return
    }

    if (page === "suppliers"){ 
      initializeSuppliers()
      return
    }
       
}

function initializeSuppliers() {
    'use strict';
    var root = document.getElementById('suppliersModule');
    if (!root || root.dataset.supInit === '1') return;
    root.dataset.supInit = '1';
    var constructionResourceSite = root.dataset.constructionSite || '';
    var constructionModuleId = root.dataset.constructionModule || '';
    var userHandoff = root.dataset.userHandoff === 'true';
    var returningToUsersWizard = false;
    if (constructionResourceSite) {
      var returnButton = root.querySelector('[data-construction-supplier-return]');
      if (returnButton) returnButton.addEventListener('click', function () {
        window.sessionStorage.setItem('constructionReturnSection', 'resources');
        if (typeof window.loadPage === 'function') window.loadPage('/construction/site/' + encodeURIComponent(constructionResourceSite), null, 'construction').then(function () { setActiveSidebarPage('home'); });
      });
    }

    function procurementSupplierHandoff() {
      try { return JSON.parse(window.sessionStorage.getItem('constructionProcurementSupplierHandoff') || 'null'); } catch (e) { return null; }
    }
    function returnToUsersWizard(supplierId) {
      returningToUsersWizard = true;
      var url = '/users/?resume_wizard=1&created_person_type=supplier';
      if (supplierId != null) url += '&created_person_id=' + encodeURIComponent(supplierId);
      if (typeof window.loadPage === 'function') window.loadPage(url, null, 'users');
    }
    function returnToProcurement(supplierId) {
      var context = procurementSupplierHandoff();
      if (!context || !context.siteId) return false;
      if (supplierId != null) context.supplierId = supplierId;
      context.phase = 'return';
      try { window.sessionStorage.setItem('constructionProcurementSupplierHandoff', JSON.stringify(context)); } catch (e) { }
      var main = document.getElementById('mainContent');
      if (!main) return false;
      main.classList.add('loading');
      fetch('/construction/site/' + encodeURIComponent(context.siteId), { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
        .then(function (response) { if (!response.ok) throw new Error('Could not return to the construction site.'); return response.text(); })
        .then(function (html) {
          main.innerHTML = html;
          var constructionRoot = main.querySelector('[data-module="construction"]');
          if (constructionRoot && typeof window.initializeConstruction === 'function') window.initializeConstruction(constructionRoot);
          setActiveSidebarPage('construction');
        })
        .catch(function (error) { console.error(error); })
        .then(function () { main.classList.remove('loading'); });
      return true;
    }

    var API = (root.dataset.apiBase || '/suppliers/api').replace(/\/$/, '');
    var CAN = { create: root.dataset.canCreate === 'true', edit: root.dataset.canEdit === 'true', del: root.dataset.canDelete === 'true', status: root.dataset.canStatus === 'true' };
    var $ = function (s, c) { return (c || root).querySelector(s); };
    var $$ = function (s, c) { return Array.prototype.slice.call((c || root).querySelectorAll(s)); };

    var meta = { categories: [], statuses: {}, payment_terms: [], units: [], modules: [], multi_domain: false };
    var st = { items: [], total: 0, page: 1, pages: 1, perPage: 10, loadId: 0, cur: null, tab: 'overview', lastFocus: null,
               f: { q: '', status: '', category: '', module_id: '', preferred: false, sort: 'name', dir: 'asc' } };
    if (constructionResourceSite && constructionModuleId) st.f.module_id = constructionModuleId;
    var TONE = { active: 'ok', on_hold: 'warn', inactive: '', blacklisted: 'bad' };
    var ICON = { active: 'fa-circle-check', on_hold: 'fa-pause', inactive: 'fa-minus', blacklisted: 'fa-ban' };

    /* ---------- utilities ---------- */
    var esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };
    var money = function (n) { return 'KES ' + Math.round(Number(n) || 0).toLocaleString('en-KE'); };
    var fdate = function (v) { var d = new Date(v); return isNaN(d) ? '—' : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }); };
    var fdt = function (v) { var d = new Date(v); return isNaN(d) ? '' : d.toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }); };
    var ic = function (n) { return '<i class="fa-solid ' + n + '" aria-hidden="true"></i>'; };
    var stars = function (r) { var n = Math.round(Number(r) || 0); return '<span class="sup-stars" role="img" aria-label="Rating ' + (Number(r) || 0).toFixed(1) + ' out of 5">' + '★'.repeat(n) + '<span>' + '★'.repeat(5 - n) + '</span></span>'; };
    var badge = function (s) { return '<span class="sup-badge" data-tone="' + (TONE[s] || '') + '">' + ic(ICON[s] || 'fa-circle') + ' ' + esc(meta.statuses[s] || s) + '</span>'; };
    var debounce = function (fn, ms) { var t; return function () { var a = arguments; clearTimeout(t); t = setTimeout(function () { fn.apply(null, a); }, ms); }; };

    function ApiErr(message, status, fields) { this.message = message; this.status = status || 0; this.fields = fields || {}; }
    function friendly(s) {
        return s === 401 ? 'Your session has expired. Please sign in again.' : s === 403 ? 'You do not have permission to do that.' : s === 404 ? 'That record could not be found.' :
            s === 409 ? 'This action conflicts with the current state of the record.' : s >= 500 ? 'Something went wrong on the server. Please try again.' : 'The request could not be completed.';
    }
    function csrf() { var m = document.querySelector('meta[name="csrf-token"]'); return m ? { 'X-CSRFToken': m.content } : {}; }
    function api(method, path, body) {
        var headers = Object.assign({ Accept: 'application/json' }, body ? { 'Content-Type': 'application/json' } : {}, csrf());
        return fetch(API + path, { method: method, headers: headers, credentials: 'same-origin', body: body ? JSON.stringify(body) : undefined })
            .catch(function () { throw new ApiErr('Cannot reach the server. Check your connection and try again.', 0); })
            .then(function (res) {
                return res.json().catch(function () { return null; }).then(function (data) {
                    if (!res.ok) throw new ApiErr((data && data.error) || friendly(res.status), res.status, data && data.fields);
                    return data || {};
                });
            });
    }
    function toast(text, tone) {
        var el = document.createElement('div'); el.className = 'sup-toast'; if (tone) el.dataset.tone = tone;
        el.innerHTML = ic(tone === 'error' ? 'fa-circle-exclamation' : 'fa-circle-check') + '<span>' + esc(text) + '</span>';
        $('#supToasts').appendChild(el); setTimeout(function () { el.remove(); }, tone === 'error' ? 7000 : 4000);
    }

    /* ---------- list ---------- */
    function query() {
        var p = new URLSearchParams({ q: st.f.q, status: st.f.status, category: st.f.category, sort: st.f.sort, dir: st.f.dir });
        if (st.f.module_id) p.set('module_id', st.f.module_id);
        if (st.f.preferred) p.set('preferred', '1');
        return p;
    }
    function loadList() {
        var id = ++st.loadId, p = query(); p.set('page', st.page); p.set('per_page', st.perPage);
        $('#supList').setAttribute('aria-busy', 'true'); $('#supAlert').hidden = true;
        return api('GET', '/suppliers?' + p).then(function (d) {
            if (id !== st.loadId) return;
            st.items = d.items; st.total = d.total; st.page = d.page; st.pages = d.pages;
            renderList(); renderPager();
        }).catch(function (e) {
            if (id !== st.loadId) return;
            var a = $('#supAlert'); a.hidden = false;
            a.innerHTML = '<span>' + ic('fa-triangle-exclamation') + ' ' + esc(e.message) + '</span><button type="button" class="sup-btn" data-act="retry">Try again</button>';
        }).then(function () { if (id === st.loadId) $('#supList').setAttribute('aria-busy', 'false'); });
    }
    function sortHead(label, key) {
        var on = st.f.sort === key, dir = on ? st.f.dir : '';
        return '<th scope="col" aria-sort="' + (on ? (dir === 'asc' ? 'ascending' : 'descending') : 'none') + '"><button type="button" data-act="sort" data-key="' + key + '">' + label + (on ? ' ' + ic(dir === 'asc' ? 'fa-arrow-up' : 'fa-arrow-down') : '') + '</button></th>';
    }
    function renderList() {
        var el = $('#supList');
        if (!st.items.length) {
            var filtered = st.f.q || st.f.status || st.f.category || st.f.module_id || st.f.preferred;
            el.innerHTML = '<div class="sup-empty">' + ic('fa-store') + '<strong>' + (filtered ? 'No suppliers match your filters' : 'No suppliers yet') + '</strong><span>' +
                (filtered ? 'Try clearing the search or filters.' : 'Add your first supplier to start sourcing.') + '</span>' +
                (filtered ? '<button type="button" class="sup-btn" data-act="clear">Clear filters</button>' : (CAN.create ? '<button type="button" class="sup-btn sup-btn-primary" data-act="add">Add supplier</button>' : '')) + '</div>';
            return;
        }
        el.innerHTML = '<div class="sup-table-wrap"><table class="sup-table"><thead><tr>' + sortHead('Supplier', 'name') + (meta.multi_domain ? sortHead('Module', 'module') : '') + sortHead('Category', 'category') + '<th scope="col">Contact</th>' +
            sortHead('Terms', 'payment_terms') + sortHead('Rating', 'rating') + sortHead('Status', 'status') + sortHead('Spend', 'total_spend') + '</tr></thead><tbody>' +
            st.items.map(function (r) {
                return '<tr data-act="open" data-id="' + r.id + '" tabindex="0" aria-label="Open supplier details: ' + esc(r.name) + '"><td class="first"><strong class="sup-name">' + esc(r.name) + '</strong>' + (r.preferred ? ' <span class="sup-badge" data-tone="info">' + ic('fa-star') + ' Preferred</span>' : '') +
                    '<span class="sup-small">' + esc(r.code) + (r.city ? ' · ' + esc(r.city) : '') + ' · ' + r.material_count + ' materials</span></td>' +
                    (meta.multi_domain ? '<td data-label="Module">' + esc(r.module_name) + '</td>' : '') +
                    '<td data-label="Category">' + esc(r.category) + '</td>' +
                    '<td data-label="Contact">' + esc(r.primary_contact || '—') + '<span class="sup-small">' + esc(r.phone || r.email || '') + '</span></td>' +
                    '<td data-label="Terms">' + esc(r.payment_terms) + '</td><td data-label="Rating">' + (r.rating ? stars(r.rating) : '<span class="sup-small">Not rated</span>') + '</td>' +
                    '<td data-label="Status">' + badge(r.status) + '</td><td data-label="Spend">' + money(r.total_spend) + '</td></tr>';
            }).join('') + '</tbody></table></div>';
    }
    function renderPager() {
        var el = $('#supPager');
        if (st.total <= st.perPage) { el.innerHTML = '<span>' + st.total + (st.total === 1 ? ' supplier' : ' suppliers') + '</span>'; return; }
        var from = (st.page - 1) * st.perPage + 1, to = Math.min(st.page * st.perPage, st.total);
        el.innerHTML = '<span>Showing ' + from + '–' + to + ' of ' + st.total + '</span><div><button type="button" class="sup-btn" data-act="page" data-dir="-1"' + (st.page <= 1 ? ' disabled' : '') + '>' + ic('fa-chevron-left') + ' Previous</button><span>Page ' + st.page + ' of ' + st.pages +
            '</span><button type="button" class="sup-btn" data-act="page" data-dir="1"' + (st.page >= st.pages ? ' disabled' : '') + '>Next ' + ic('fa-chevron-right') + '</button></div>';
    }

    /* ---------- dialogs ---------- */
    var modalOnClose = null;
    function showModal(title, html) {
        var m = $('#supModal'); if (m.hidden) st.lastFocus = document.activeElement;
        $('#supModalTitle').textContent = title; $('#supModalBody').innerHTML = html; m.hidden = false;
        var f = $('#supModalBody input:not([type=hidden]), #supModalBody select, #supModalBody textarea, #supModalBody button'); if (f) f.focus();
    }
    function closeModal() {
        if (userHandoff && !returningToUsersWizard) { returnToUsersWizard(null); return; }
        var m = $('#supModal'); if (m.hidden) return; m.hidden = true; $('#supModalBody').innerHTML = '';
        var back = $('#supDetail').hidden ? st.lastFocus : $('#supDetail'); if (back && back.focus && back.isConnected) back.focus();
    }
    function fieldHtml(f, v) {
        var id = 'f_' + f.name, val = v == null ? '' : v, req = f.required ? ' required aria-required="true"' : '', c = '';
        if (f.type === 'checkbox') return '<label class="sup-field check wide"><input type="checkbox" name="' + f.name + '"' + (val ? ' checked' : '') + '><span class="l">' + esc(f.label) + '</span></label>';
        if (f.type === 'select') c = '<select id="' + id + '" name="' + f.name + '"' + (f.multiple ? ' multiple size="' + Math.min(f.options.length, 5) + '"' : '') + req + '>' + (f.blank ? '<option value="">' + esc(f.blank) + '</option>' : '') + f.options.map(function (o) {
            var ov = Array.isArray(o) ? o[0] : o, ol = Array.isArray(o) ? o[1] : o, selected = f.multiple ? (Array.isArray(val) && val.map(String).indexOf(String(ov)) !== -1) : String(ov) === String(val); return '<option value="' + esc(ov) + '"' + (selected ? ' selected' : '') + '>' + esc(ol) + '</option>'; }).join('') + '</select>';
        else if (f.type === 'textarea') c = '<textarea id="' + id + '" name="' + f.name + '" rows="3"' + req + '>' + esc(val) + '</textarea>';
        else c = '<input id="' + id + '" name="' + f.name + '" type="' + (f.type || 'text') + '" value="' + esc(val) + '"' + req + (f.step ? ' step="' + f.step + '"' : '') + (f.min != null ? ' min="' + f.min + '"' : '') + (f.placeholder ? ' placeholder="' + esc(f.placeholder) + '"' : '') + (f.autocomplete ? ' autocomplete="' + f.autocomplete + '"' : '') + '>';
        return '<div class="sup-field' + (f.wide ? ' wide' : '') + '" data-field="' + f.name + '"><label for="' + id + '"><span class="l">' + esc(f.label) + (f.required ? ' *' : '') + '</span></label>' + c + (f.hint ? '<span class="hint">' + esc(f.hint) + '</span>' : '') + '<span class="err" role="alert"></span></div>';
    }
    function openForm(o) {
        var vals = o.values || {};
        var body = '<form novalidate>' + o.sections.map(function (s) {
            return '<fieldset class="sup-fieldset">' + (s.title ? '<legend>' + esc(s.title) + '</legend>' : '') + '<div class="sup-fields">' + s.fields.map(function (f) { return fieldHtml(f, vals[f.name]); }).join('') + '</div></fieldset>';
        }).join('') + '<div class="sup-form-error" role="alert" hidden></div><div class="sup-form-foot"><button type="button" class="sup-btn" data-act="close-modal">Cancel</button><button type="submit" class="sup-btn sup-btn-primary">' + esc(o.submit || 'Save') + '</button></div></form>';
        showModal(o.title, body);
        var form = $('#supModalBody form'), fields = [].concat.apply([], o.sections.map(function (s) { return s.fields; }));
        function showErrors(errs, msg) {
            $$('.sup-field[data-field]', form).forEach(function (w) { var e = errs[w.dataset.field]; w.dataset.invalid = e ? '1' : ''; $('.err', w).textContent = e || ''; });
            var fe = $('.sup-form-error', form); fe.hidden = !msg; fe.textContent = msg || '';
            var first = $('.sup-field[data-invalid="1"] input, .sup-field[data-invalid="1"] select, .sup-field[data-invalid="1"] textarea', form); if (first) first.focus();
        }
        form.addEventListener('submit', function (ev) {
            ev.preventDefault();
            var values = {}, errs = {};
            fields.forEach(function (f) {
                var el = form.elements[f.name]; var v = f.type === 'checkbox' ? el.checked : (f.multiple ? Array.from(el.selectedOptions).map(function (option) { return option.value; }) : el.value.trim()); values[f.name] = v;
                if (f.required && (v === '' || v == null)) errs[f.name] = 'This field is required.';
            });
            if (Object.keys(errs).length) { showErrors(errs, ''); return; }
            showErrors({}, '');
            var btn = $('button[type=submit]', form); btn.disabled = true;
            Promise.resolve().then(function () { return o.onSubmit(values); }).then(function () { closeModal(); }).catch(function (e) {
                showErrors(e.fields || {}, Object.keys(e.fields || {}).length ? '' : (e.message || 'Could not save.'));
                if (e.fields && Object.keys(e.fields).length && e.message) { var fe = $('.sup-form-error', form); fe.hidden = false; fe.textContent = e.message; }
            }).then(function () { btn.disabled = false; });
        });
    }
    function openConfirm(o) {
        showModal(o.title, '<p>' + esc(o.message) + '</p><div class="sup-form-error" role="alert" hidden></div><div class="sup-form-foot"><button type="button" class="sup-btn" data-act="close-modal">Cancel</button><button type="button" class="sup-btn ' + (o.danger ? 'sup-btn-danger' : 'sup-btn-primary') + '" data-act="confirm-ok">' + esc(o.confirm || 'Confirm') + '</button></div>');
        modalOnClose = function () {
            var b = $('[data-act="confirm-ok"]'); b.disabled = true;
            Promise.resolve(o.onConfirm()).then(closeModal).catch(function (e) { b.disabled = false; var fe = $('#supModalBody .sup-form-error'); fe.hidden = false; fe.textContent = e.message; });
        };
    }

    /* ---------- schemas ---------- */
    function supplierSections() {
        var terms = meta.payment_terms;
        var businessFields = [
            { name: 'name', label: 'Supplier name', required: true, wide: true, autocomplete: 'off' },
            { name: 'category', label: 'Category', type: 'select', options: meta.categories, required: true }
        ];
        if (meta.multi_domain && !constructionResourceSite) businessFields.push({ name: 'module_ids', label: 'Associated modules', type: 'select', options: meta.modules.map(function (m) { return [m.id, m.name]; }), multiple: true, required: true, hint: 'Select every enabled module this supplier serves.' });
        businessFields.push({ name: 'preferred', label: 'Preferred supplier', type: 'checkbox' });
        return [
            { title: 'Business', fields: businessFields },
            { title: 'Contact and location', fields: [
                { name: 'phone', label: 'Phone', type: 'tel', placeholder: '+254 7XX XXX XXX' },
                { name: 'email', label: 'Email', type: 'email' },
                { name: 'website', label: 'Website' }, { name: 'city', label: 'City / town' },
                { name: 'address', label: 'Address', wide: true }, { name: 'country', label: 'Country' }] },
            { title: 'Commercial terms', fields: [
                { name: 'payment_terms', label: 'Payment terms', type: 'select', options: terms },
                { name: 'credit_limit', label: 'Credit limit (KES)', type: 'number', min: 0, step: 'any' },
                { name: 'tax_pin', label: 'Tax PIN', hint: 'Optional' }] },
            { title: 'Notes', fields: [{ name: 'notes', label: 'Internal notes', type: 'textarea', wide: true }] }
        ];
    }
    function numify(v, keys) { var o = Object.assign({}, v); keys.forEach(function (k) { if (o[k] !== undefined) o[k] = o[k] === '' ? '' : Number(o[k]); }); return o; }

    /* ---------- detail ---------- */
    function openDetail(id, tab) {
        return api('GET', '/suppliers/' + id).then(function (d) {
            var first = $('#supDetail').hidden; if (first) st.lastFocus = document.activeElement;
            st.cur = d.supplier; st.tab = tab || (first ? 'overview' : st.tab);
            $('#supDetail').hidden = false; $('#supBackdrop').hidden = false; renderDetail();
            if (first) $('#supDetail [data-act="close-detail"]').focus();
            history.replaceState && history.replaceState(null, '', location.pathname + location.search + '#supplier-' + id);
        }).catch(function (e) { toast(e.message, 'error'); });
    }
    function closeDetail() {
        $('#supDetail').hidden = true; $('#supBackdrop').hidden = true; st.cur = null;
        if (st.lastFocus && st.lastFocus.isConnected) st.lastFocus.focus();
        history.replaceState && history.replaceState(null, '', location.pathname + location.search);
    }
    function reloadDetail() { return st.cur ? api('GET', '/suppliers/' + st.cur.id).then(function (d) { st.cur = d.supplier; renderDetail(); }) : Promise.resolve(); }
    function afterChange(msg) { if (msg) toast(msg); return Promise.all([loadList(), reloadDetail()]); }

    function renderDetail() {
        var s = st.cur; if (!s) return;
        $('#supDetailHead').innerHTML = '<span class="sup-small">' + esc(s.code) + '</span><h2 id="supDetailTitle">' + esc(s.name) + '</h2><div>' + badge(s.status) + (s.preferred ? ' <span class="sup-badge" data-tone="info">' + ic('fa-star') + ' Preferred</span>' : '') + ' <span class="sup-badge">' + esc(s.category) + '</span>' + (meta.multi_domain ? ' <span class="sup-badge">' + esc(s.module_name) + '</span>' : '') + '</div>';
        $('#supDetailActions').innerHTML = (CAN.edit ? '<button type="button" class="sup-btn" data-act="edit">' + ic('fa-pen') + ' Edit</button><button type="button" class="sup-btn" data-act="toggle-pref" aria-pressed="' + !!s.preferred + '">' + ic('fa-star') + (s.preferred ? ' Remove preferred' : ' Mark preferred') + '</button>' : '') +
            (CAN.status ? '<button type="button" class="sup-btn" data-act="status">' + ic('fa-toggle-on') + ' Change status</button>' : '') + (CAN.del ? '<button type="button" class="sup-btn" data-act="delete">' + ic('fa-trash') + ' Delete</button>' : '');
        $$('.sup-tabs button').forEach(function (b) { var on = b.dataset.tab === st.tab; b.setAttribute('aria-selected', on); b.tabIndex = on ? 0 : -1; });
        var body = $('#supDetailBody'), t = st.tab;
        body.innerHTML = t === 'overview' ? tabOverview(s) : t === 'contacts' ? tabContacts(s) : t === 'materials' ? tabMaterials(s) : t === 'performance' ? tabPerformance(s) : tabActivity(s);
    }
    function dd(l, v, wide) { return '<div' + (wide ? ' class="wide"' : '') + '><dt>' + l + '</dt><dd>' + (v || '—') + '</dd></div>'; }
    function tabOverview(s) {
        var web = s.website ? '<a href="' + esc(/^https?:/.test(s.website) ? s.website : 'https://' + s.website) + '" target="_blank" rel="noopener">' + esc(s.website) + '</a>' : '';
        return (s.notes ? '<p class="sup-note">' + esc(s.notes) + '</p>' : '') + '<dl class="sup-grid">' +
            dd('Phone', s.phone ? '<a href="tel:' + esc(s.phone.replace(/\s/g, '')) + '">' + esc(s.phone) + '</a>' : '') + dd('Email', s.email ? '<a href="mailto:' + esc(s.email) + '">' + esc(s.email) + '</a>' : '') + dd('Website', web) +
            dd('Address', esc([s.address, s.city, s.country].filter(Boolean).join(', ')), true) + dd('Payment terms', esc(s.payment_terms)) + dd('Credit limit', money(s.credit_limit)) + dd('Tax PIN', esc(s.tax_pin)) +
            dd('Added', fdate(s.created_at)) + dd('Last updated', fdate(s.updated_at)) + '</dl>';
    }
    function tabContacts(s) {
        return '<div class="sup-section-head"><h3>Contacts (' + s.contacts.length + ')</h3>' + (CAN.edit ? '<button type="button" class="sup-btn" data-act="contact-add">' + ic('fa-plus') + ' Add contact</button>' : '') + '</div>' +
            (s.contacts.length ? '<div class="sup-cards">' + s.contacts.map(function (c) {
                return '<div class="sup-card"><div><strong>' + esc(c.name) + '</strong> ' + (c.primary ? '<span class="sup-badge" data-tone="ok">Primary</span>' : '') + '<span class="sup-small">' + esc(c.role || 'No role set') + '</span>' +
                    '<span class="sup-small">' + (c.phone ? '<a href="tel:' + esc(c.phone.replace(/\s/g, '')) + '">' + esc(c.phone) + '</a>' : '') + (c.phone && c.email ? ' · ' : '') + (c.email ? '<a href="mailto:' + esc(c.email) + '">' + esc(c.email) + '</a>' : '') + '</span></div>' +
                    (CAN.edit ? '<div class="sup-card-actions"><button type="button" class="sup-icon" data-act="contact-edit" data-id="' + c.id + '" aria-label="Edit ' + esc(c.name) + '">' + ic('fa-pen') + '</button><button type="button" class="sup-icon" data-act="contact-del" data-id="' + c.id + '" aria-label="Remove ' + esc(c.name) + '">' + ic('fa-trash') + '</button></div>' : '') + '</div>';
            }).join('') + '</div>' : '<div class="sup-empty">' + ic('fa-address-book') + '<span>No contacts yet.</span></div>');
    }
    function tabMaterials(s) {
        return '<div class="sup-section-head"><h3>Materials supplied (' + s.materials.length + ')</h3>' + (CAN.edit ? '<button type="button" class="sup-btn" data-act="mat-add">' + ic('fa-plus') + ' Add material</button>' : '') + '</div>' +
            (s.materials.length ? '<div class="sup-table-wrap"><table class="sup-table"><thead><tr><th scope="col">Material</th><th scope="col">Unit</th><th scope="col">Indicative price</th><th scope="col">Lead time</th><th scope="col"><span class="sr-only" style="position:absolute;left:-9999px">Actions</span></th></tr></thead><tbody>' + s.materials.map(function (m) {
                return '<tr><td class="first">' + esc(m.name) + '</td><td data-label="Unit">' + esc(m.unit) + '</td><td data-label="Indicative price">' + money(m.unit_price) + '</td><td data-label="Lead time">' + m.lead_time_days + ' day' + (m.lead_time_days === 1 ? '' : 's') + '</td><td>' +
                    (CAN.edit ? '<button type="button" class="sup-icon" data-act="mat-edit" data-id="' + m.id + '" aria-label="Edit ' + esc(m.name) + '">' + ic('fa-pen') + '</button><button type="button" class="sup-icon" data-act="mat-del" data-id="' + m.id + '" aria-label="Remove ' + esc(m.name) + '">' + ic('fa-trash') + '</button>' : '') + '</td></tr>';
            }).join('') + '</tbody></table></div><p class="sup-small">Prices are indicative. Actual prices come from quotations.</p>' : '<div class="sup-empty">' + ic('fa-boxes-stacked') + '<span>No materials listed yet.</span></div>');
    }
    function tabPerformance(s) {
        var max = Math.max.apply(null, s.monthly_spend.concat([1])), now = new Date();
        var bars = s.monthly_spend.map(function (v, i) {
            var d = new Date(now.getFullYear(), now.getMonth() - (5 - i), 1);
            return '<div class="sup-bar" title="' + esc(money(v)) + '"><i style="height:' + Math.round(v / max * 100) + '%"></i>' + d.toLocaleDateString('en-GB', { month: 'short' }) + '</div>';
        }).join('');
        return '<div class="sup-metrics"><div class="sup-metric"><strong>' + (s.on_time_rate || 0) + '%</strong><span>On-time delivery</span></div><div class="sup-metric"><strong>' + s.orders_count + '</strong><span>Orders placed</span></div><div class="sup-metric"><strong>' + money(s.total_spend) + '</strong><span>Total spend</span></div></div>' +
            '<div class="sup-section-head"><h3>Rating</h3></div><p>' + (CAN.edit ? '<span class="sup-rate" role="group" aria-label="Set rating">' + [1, 2, 3, 4, 5].map(function (n) { return '<button type="button" data-act="rate" data-n="' + n + '" data-on="' + (n <= Math.round(s.rating) ? 1 : 0) + '" aria-label="' + n + ' star' + (n > 1 ? 's' : '') + '">★</button>'; }).join('') + '</span> ' : stars(s.rating)) +
            ' <span class="sup-small" style="display:inline">' + (s.rating ? Number(s.rating).toFixed(1) + ' out of 5' : 'Not rated yet') + '</span></p>' +
            '<div class="sup-section-head" style="margin-top:18px"><h3>Spend, last 6 months</h3></div><div class="sup-bars">' + bars + '</div>';
    }
    function tabActivity(s) {
        return '<div class="sup-section-head"><h3>Activity</h3></div><ol class="sup-timeline">' + s.history.slice().reverse().map(function (h) { return '<li><time datetime="' + esc(h.at) + '">' + esc(fdt(h.at)) + '</time>' + esc(h.event) + (h.by ? ' <span class="sup-small" style="display:inline">· ' + esc(h.by) + '</span>' : '') + '</li>'; }).join('') + '</ol>';
    }

    /* ---------- actions ---------- */
    var contactFields = [{ name: 'name', label: 'Name', required: true, wide: true }, { name: 'role', label: 'Role' }, { name: 'phone', label: 'Phone', type: 'tel' }, { name: 'email', label: 'Email', type: 'email', wide: true }, { name: 'primary', label: 'Primary contact', type: 'checkbox' }];
    function materialFields(s) {
        var moduleIds = (s && s.module_ids) || (s && s.module_id ? [s.module_id] : meta.modules.map(function (m) { return m.id; }));
        var catalogs = moduleIds.map(function (id) { return meta.suggestions_by_module[String(id)]; }).filter(Boolean);
        var names = Array.from(new Set([].concat.apply([], catalogs.map(function (catalog) { return catalog.items || []; })).map(function (item) { return item.name; })));
        var kind = catalogs.some(function (catalog) { return catalog.kind === 'materials'; }) ? 'Material / item' : 'Supply or service';
        var hint = names.length ? 'Suggested for this supplier’s modules: ' + names.join(', ') + '. You can also enter another item.' : 'Enter an item or service this supplier provides.';
        return [{ name: 'name', label: kind, required: true, wide: true, hint: hint }, { name: 'unit', label: 'Unit', type: 'select', options: meta.units }, { name: 'unit_price', label: 'Indicative price (KES)', type: 'number', min: 0, step: 'any' }, { name: 'lead_time_days', label: 'Lead time (days)', type: 'number', min: 0, step: '1' }];
    }
    var ACT = {
        'add': function () { openForm({ title: 'Add supplier', submit: 'Create supplier', sections: supplierSections(), values: { category: meta.categories[0], module_ids: constructionResourceSite && constructionModuleId ? [String(constructionModuleId)] : meta.modules.map(function (m) { return String(m.id); }), payment_terms: '30 days', country: 'Kenya', credit_limit: 0 },
            onSubmit: function (v) { if (constructionResourceSite && constructionModuleId) v.module_ids = [Number(constructionModuleId)]; if (Array.isArray(v.module_ids)) v.module_ids = v.module_ids.map(Number); return api('POST', '/suppliers', numify(v, ['credit_limit'])).then(function (d) { if (userHandoff) { toast('Supplier created. Returning to user setup.'); returnToUsersWizard(d.supplier.id); return; } if (procurementSupplierHandoff()) { toast('Supplier created. Returning to procurement.'); setTimeout(function () { returnToProcurement(d.supplier.id); }, 0); return; } return loadList().then(function () { toast('Supplier created.'); openDetail(d.supplier.id, 'contacts'); }); }); } }); },
        'edit': function () { var s = st.cur; openForm({ title: 'Edit supplier', sections: supplierSections(), values: s, onSubmit: function (v) { if (v.module_ids) v.module_ids = v.module_ids.map(Number); return api('PATCH', '/suppliers/' + s.id, numify(v, ['credit_limit'])).then(function () { return afterChange('Supplier updated.'); }); } }); },
        'toggle-pref': function () { var s = st.cur; api('PATCH', '/suppliers/' + s.id, { preferred: !s.preferred }).then(function () { return afterChange(s.preferred ? 'Removed from preferred suppliers.' : 'Marked as preferred.'); }).catch(function (e) { toast(e.message, 'error'); }); },
        'status': function () { var s = st.cur; openForm({ title: 'Change status', submit: 'Update status', sections: [{ fields: [
            { name: 'status', label: 'New status', type: 'select', options: Object.keys(meta.statuses).filter(function (k) { return k !== s.status; }).map(function (k) { return [k, meta.statuses[k]]; }), required: true, wide: true },
            { name: 'reason', label: 'Reason', type: 'textarea', wide: true, hint: 'Required for On hold and Blacklisted.' }] }],
            onSubmit: function (v) { return api('POST', '/suppliers/' + s.id + '/status', v).then(function () { return afterChange('Status updated.'); }); } }); },
        'delete': function () { var s = st.cur; openConfirm({ title: 'Delete supplier', message: 'Delete ' + s.name + '? This cannot be undone. Suppliers with order history cannot be deleted; set them to inactive instead.', confirm: 'Delete supplier', danger: true,
            onConfirm: function () { return api('DELETE', '/suppliers/' + s.id).then(function () { closeDetail(); toast('Supplier deleted.'); return loadList(); }); } }); },
        'contact-add': function () { var s = st.cur; openForm({ title: 'Add contact', sections: [{ fields: contactFields }], values: { primary: !s.contacts.length }, onSubmit: function (v) { return api('POST', '/suppliers/' + s.id + '/contacts', v).then(function () { return afterChange('Contact added.'); }); } }); },
        'contact-edit': function (el) { var s = st.cur, c = s.contacts.filter(function (x) { return String(x.id) === el.dataset.id; })[0]; openForm({ title: 'Edit contact', sections: [{ fields: contactFields }], values: c, onSubmit: function (v) { return api('PATCH', '/suppliers/' + s.id + '/contacts/' + c.id, v).then(function () { return afterChange('Contact updated.'); }); } }); },
        'contact-del': function (el) { var s = st.cur, c = s.contacts.filter(function (x) { return String(x.id) === el.dataset.id; })[0]; openConfirm({ title: 'Remove contact', message: 'Remove ' + c.name + ' from this supplier?', confirm: 'Remove', danger: true, onConfirm: function () { return api('DELETE', '/suppliers/' + s.id + '/contacts/' + c.id).then(function () { return afterChange('Contact removed.'); }); } }); },
        'mat-add': function () { var s = st.cur; openForm({ title: 'Add supplied item or service', sections: [{ fields: materialFields(s) }], values: { unit: 'unit', unit_price: 0, lead_time_days: 2 }, onSubmit: function (v) { return api('POST', '/suppliers/' + s.id + '/materials', numify(v, ['unit_price', 'lead_time_days'])).then(function () { return afterChange('Supplier item added.'); }); } }); },
        'mat-edit': function (el) { var s = st.cur, m = s.materials.filter(function (x) { return String(x.id) === el.dataset.id; })[0]; openForm({ title: 'Edit supplied item or service', sections: [{ fields: materialFields(s) }], values: m, onSubmit: function (v) { return api('PATCH', '/suppliers/' + s.id + '/materials/' + m.id, numify(v, ['unit_price', 'lead_time_days'])).then(function () { return afterChange('Supplier item updated.'); }); } }); },
        'mat-del': function (el) { var s = st.cur, m = s.materials.filter(function (x) { return String(x.id) === el.dataset.id; })[0]; openConfirm({ title: 'Remove material', message: 'Remove ' + m.name + ' from this supplier’s list?', confirm: 'Remove', danger: true, onConfirm: function () { return api('DELETE', '/suppliers/' + s.id + '/materials/' + m.id).then(function () { return afterChange('Material removed.'); }); } }); },
        'rate': function (el) { api('PATCH', '/suppliers/' + st.cur.id, { rating: Number(el.dataset.n) }).then(function () { return afterChange('Rating saved.'); }).catch(function (e) { toast(e.message, 'error'); }); },
        'open': function (el) { openDetail(el.dataset.id); },
        'close-detail': closeDetail, 'close-modal': function () { closeModal(); if (procurementSupplierHandoff()) returnToProcurement(); },
        'confirm-ok': function () { if (modalOnClose) modalOnClose(); },
        'retry': function () { loadList(); },
        'clear': function () { st.f.q = ''; st.f.status = ''; st.f.category = ''; st.f.module_id = ''; st.f.preferred = false; $('#supSearch').value = ''; $('#supStatus').value = ''; $('#supCategory').value = ''; $('#supModule').value = ''; $('#supPreferred').checked = false; st.page = 1; loadList(); },
        'sort': function (el) { var k = el.dataset.key; st.f.dir = st.f.sort === k && st.f.dir === 'asc' ? 'desc' : 'asc'; st.f.sort = k; st.page = 1; syncSortSelect(); loadList(); },
        'page': function (el) { st.page = Math.min(Math.max(st.page + Number(el.dataset.dir), 1), st.pages); loadList(); },
        'export': function () { var a = document.createElement('a'); a.href = API + '/suppliers/export.csv?' + query(); a.download = 'suppliers.csv'; document.body.appendChild(a); a.click(); a.remove(); }
    };
    function syncSortSelect() { var v = st.f.sort + ':' + st.f.dir, sel = $('#supSort'); sel.value = $$('option', sel).some(function (o) { return o.value === v; }) ? v : sel.value; }

    /* ---------- events (delegated on the module root: no duplicate listeners) ---------- */
    root.addEventListener('click', function (e) {
        var t = e.target.closest('[data-act]'); if (t && root.contains(t) && ACT[t.dataset.act]) { e.preventDefault(); ACT[t.dataset.act](t); return; }
        var tab = e.target.closest('.sup-tabs [data-tab]'); if (tab) { st.tab = tab.dataset.tab; renderDetail(); return; }
        if (e.target.id === 'supBackdrop') closeDetail(); else if (e.target.id === 'supModal') closeModal();
    });
    root.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') { if (!$('#supModal').hidden) { closeModal(); e.stopPropagation(); } else if (!$('#supDetail').hidden) closeDetail(); return; }
        var supplierRow = e.target.closest && e.target.closest('.sup-list .sup-table tbody tr[data-act="open"]');
        if (supplierRow && (e.key === 'Enter' || e.key === ' ')) {
            e.preventDefault();
            ACT.open(supplierRow);
            return;
        }
        var tab = e.target.closest && e.target.closest('.sup-tabs [data-tab]');
        if (tab && (e.key === 'ArrowRight' || e.key === 'ArrowLeft')) { var tabs = $$('.sup-tabs [data-tab]'), i = tabs.indexOf(tab) + (e.key === 'ArrowRight' ? 1 : -1); var n = tabs[(i + tabs.length) % tabs.length]; st.tab = n.dataset.tab; renderDetail(); $('.sup-tabs [data-tab="' + st.tab + '"]').focus(); e.preventDefault(); }
        if (e.key === 'Tab') {
            var box = !$('#supModal').hidden ? $('#supModal') : (!$('#supDetail').hidden ? $('#supDetail') : null); if (!box) return;
            var f = $$('a[href],button:not([disabled]),input:not([disabled]),select,textarea,[tabindex="0"]', box).filter(function (x) { return x.offsetParent !== null; });
            if (!f.length) return; var a = f[0], z = f[f.length - 1];
            if (e.shiftKey && document.activeElement === a) { z.focus(); e.preventDefault(); } else if (!e.shiftKey && document.activeElement === z) { a.focus(); e.preventDefault(); }
        }
    });
    var onSearch = debounce(function () { st.page = 1; loadList(); }, 250);
    $('#supSearch').addEventListener('input', function (e) { st.f.q = e.target.value.trim(); onSearch(); });
    $('#supStatus').addEventListener('change', function (e) { st.f.status = e.target.value; st.page = 1; loadList(); });
    $('#supCategory').addEventListener('change', function (e) { st.f.category = e.target.value; st.page = 1; loadList(); });
    $('#supModule').addEventListener('change', function (e) { st.f.module_id = e.target.value; st.page = 1; loadList(); });
    $('#supPreferred').addEventListener('change', function (e) { st.f.preferred = e.target.checked; st.page = 1; loadList(); });
    $('#supSort').addEventListener('change', function (e) { var p = e.target.value.split(':'); st.f.sort = p[0]; st.f.dir = p[1]; st.page = 1; loadList(); });

    /* ---------- boot ---------- */
    if (!CAN.create) { var ab = $('[data-act="add"]'); if (ab) ab.remove(); }
    api('GET', '/meta').then(function (m) {
        meta = m;
        $('#supStatus').innerHTML += Object.keys(m.statuses).map(function (k) { return '<option value="' + k + '">' + esc(m.statuses[k]) + '</option>'; }).join('');
        $('#supCategory').innerHTML += m.categories.map(function (c) { return '<option>' + esc(c) + '</option>'; }).join('');
        if (m.multi_domain) {
            $('#supModule').hidden = false;
            $('#supModule').innerHTML += m.modules.map(function (module) { return '<option value="' + module.id + '">' + esc(module.name) + '</option>'; }).join('');
            $('#supSort').insertAdjacentHTML('beforeend', '<option value="module:asc">Module A–Z</option><option value="module:desc">Module Z–A</option>');
        }
        if (constructionResourceSite) {
            $('#supModule').hidden = true;
            $('#supModule').disabled = true;
            if (constructionModuleId) st.f.module_id = constructionModuleId;
        }
        return loadList();
    }).then(function () {
        var id = root.dataset.openId || (location.hash.match(/^#supplier-(\d+)$/) || [])[1];
        if (id) openDetail(id);
        var handoff = procurementSupplierHandoff();
        if (handoff && handoff.phase === 'open' && CAN.create) setTimeout(function () { var addButton = $('[data-act="add"]'); if (addButton) addButton.click(); }, 0);
        if (userHandoff && CAN.create) setTimeout(function () { var addButton = $('[data-act="add"]'); if (addButton) addButton.click(); }, 0);
    }).catch(function (e) {
        $('#supList').setAttribute('aria-busy', 'false'); var a = $('#supAlert'); a.hidden = false;
        a.innerHTML = '<span>' + ic('fa-triangle-exclamation') + ' ' + esc(e.message) + '</span><button type="button" class="sup-btn" onclick="location.reload()">Reload</button>';
    });
}
window.initializeSuppliers = initializeSuppliers;
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initializeSuppliers); else initializeSuppliers();

function initializeCustomers() {
  const root = document.getElementById("customersPage");
  if (!root) return;
  if (root.dataset.initialized === "true") { loadCustomers(); return; }
  root.dataset.initialized = "true";
  const userHandoff = root.dataset.userHandoff === "true";
  let returningToUsersWizard = false;

  // -----------------------------------------------------------------------
  // STATE
  // -----------------------------------------------------------------------
  const state = {
    customers: [], availabilityRequests: [], meta: null,
    filters: { q: "", module_id: "all", status: "all", connection_status: "all", has_account: "all", sort: "date_added" },
    searchDebounceTimer: null,
    selectedCustomerId: null,
    form: null,          // wizard state for add/edit
    pendingConfirm: null,
    linkPicker: null,    // { customerId, selectedUserId, onLinked }
  };

  const $ = (id) => document.getElementById(id);
  const els = {
    searchInput: $("cuSearchInput"), filterModule: $("cuFilterModule"), filterStatus: $("cuFilterStatus"),
    filterConnection: $("cuFilterConnection"), filterAccount: $("cuFilterAccount"), sort: $("cuSort"),
    loadingState: $("cuLoadingState"), errorState: $("cuErrorState"), emptyState: $("cuEmptyState"), customerList: $("cuCustomerList"),
    availabilityQueue: $("cuAvailabilityQueue"), availabilityList: $("cuAvailabilityList"), availabilityCount: $("cuAvailabilityCount"),

    drawerOverlay: $("cuDrawerOverlay"), drawer: $("cuCustomerDrawer"), drawerName: $("cuDrawerName"), drawerSub: $("cuDrawerSub"),
    drawerBody: $("cuDrawerBody"), statusToggleBtn: $("cuStatusToggleBtn"),

    formOverlay: $("cuFormOverlay"), formModal: $("cuFormModal"), formTitle: $("cuFormTitle"),
    formStepLabel: $("cuFormStepLabel"), formBody: $("cuFormBody"), formBackBtn: $("cuFormBackBtn"), formNextBtn: $("cuFormNextBtn"),

    linkOverlay: $("cuLinkOverlay"), linkModal: $("cuLinkModal"), linkSearchInput: $("cuLinkSearchInput"),
    linkResults: $("cuLinkResults"), linkConfirmBtn: $("cuLinkConfirmBtn"),

    confirmOverlay: $("cuConfirmOverlay"), confirmModal: $("cuConfirmModal"), confirmTitle: $("cuConfirmTitle"),
    confirmBody: $("cuConfirmBody"), confirmActionBtn: $("cuConfirmActionBtn"),

    toast: $("cuToast"),
  };

  // -----------------------------------------------------------------------
  // API HELPERS
  // -----------------------------------------------------------------------
  const API_BASE = "/customers";
  function returnToUsersWizard(customer) {
    returningToUsersWizard = true;
    let url = "/users/?resume_wizard=1&created_person_type=customer";
    if (customer) {
      url += `&created_person_id=${encodeURIComponent(customer.id)}&created_customer_type=${encodeURIComponent(root.dataset.handoffCustomerType || "")}`;
    }
    if (typeof window.loadPage === "function") window.loadPage(url, null, "users");
  }
  async function apiGet(path) {
    const res = await fetch(`${API_BASE}${path}`);
    const json = await res.json();
    if (!res.ok || json.status === "error") throw new Error(json.message || "Request failed.");
    return json.data;
  }
  async function apiSend(path, method, body) {
    const res = await fetch(`${API_BASE}${path}`, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    const json = await res.json();
    if (!res.ok || json.status === "error") throw new Error(json.message || "Request failed.");
    return json.data;
  }

  // -----------------------------------------------------------------------
  // OVERLAY / MODAL HELPER — never set aria-hidden on a subtree that still
  // contains the focused element; blur first, hide, then restore focus.
  // -----------------------------------------------------------------------
  function hideOverlayAndModal(overlayEl, modalEl, restoreFocusEl) {
    if (modalEl.contains(document.activeElement)) document.activeElement.blur();
    overlayEl.hidden = true;
    modalEl.hidden = true;
    modalEl.setAttribute("aria-hidden", "true");
    if (restoreFocusEl && typeof restoreFocusEl.focus === "function") restoreFocusEl.focus();
  }
  function showOverlayAndModal(overlayEl, modalEl) {
    overlayEl.hidden = false; modalEl.hidden = false; modalEl.setAttribute("aria-hidden", "false");
  }

  // -----------------------------------------------------------------------
  // TOAST / FORMAT HELPERS
  // -----------------------------------------------------------------------
  let toastTimer = null;
  function showToast(message, kind) {
    els.toast.textContent = message;
    els.toast.className = "cu-toast" + (kind ? ` cu-toast-${kind}` : "");
    els.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { els.toast.hidden = true; }, 2800);
  }
  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str == null ? "" : String(str);
    return div.innerHTML;
  }
  function initials(name) { return (name || "?").split(" ").filter(Boolean).slice(0, 2).map(w => w[0].toUpperCase()).join(""); }
  function statusBadgeClass(status) { return { Active: "cu-badge-good", Inactive: "cu-badge-neutral" }[status] || "cu-badge-neutral"; }
  function connectionBadgeClass(status) {
    return { Active: "cu-badge-good", Pending: "cu-badge-info", Suspended: "cu-badge-warn", Revoked: "cu-badge-danger" }[status] || "cu-badge-neutral";
  }
  function dlRow(label, value) {
    return `<div class="cu-dl-row"><div class="cu-dl-label">${escapeHtml(label)}</div><div class="cu-dl-value">${value === null || value === undefined || value === "" ? "—" : escapeHtml(value)}</div></div>`;
  }
  function populateSelect(selectEl, options, allLabel) {
    const current = selectEl.value;
    selectEl.innerHTML = "";
    if (allLabel !== null && allLabel !== undefined) { const o = document.createElement("option"); o.value = "all"; o.textContent = allLabel; selectEl.appendChild(o); }
    options.forEach(opt => { const o = document.createElement("option"); o.value = opt.value; o.textContent = opt.label; selectEl.appendChild(o); });
    if ([...selectEl.options].some(o => o.value === current)) selectEl.value = current;
  }
  function getModule(moduleId) { return (state.meta.modules || []).find(m => m.id === moduleId); }

  // -----------------------------------------------------------------------
  // LOAD REFERENCE DATA + LIST
  // -----------------------------------------------------------------------
  async function loadReferenceData() {
    state.meta = await apiGet("/api/meta");
    populateSelect(els.filterModule, state.meta.modules.map(m => ({ value: m.id, label: m.name })), "All modules");
    populateSelect(els.filterStatus, state.meta.business_statuses.map(s => ({ value: s, label: s })), "All statuses");
    populateSelect(els.filterConnection, state.meta.connection_statuses.map(s => ({ value: s, label: s })), "All connections");
  }

  function setListViewState(view) {
    els.loadingState.hidden = view !== "loading"; els.errorState.hidden = view !== "error";
    els.emptyState.hidden = view !== "empty"; els.customerList.hidden = view !== "ready";
  }

  async function loadCustomers() {
    setListViewState("loading");
    try {
      const p = new URLSearchParams();
      if (state.filters.q) p.set("q", state.filters.q);
      if (state.filters.module_id !== "all") p.set("module_id", state.filters.module_id);
      if (state.filters.status !== "all") p.set("status", state.filters.status);
      if (state.filters.connection_status !== "all") p.set("connection_status", state.filters.connection_status);
      if (state.filters.has_account !== "all") p.set("has_account", state.filters.has_account);
      p.set("sort", state.filters.sort);
      const [rows, availabilityRequests] = await Promise.all([
        apiGet(`/api?${p.toString()}`),
        apiGet("/api/availability-requests"),
      ]);
      state.customers = rows;
      state.availabilityRequests = availabilityRequests;
      renderAvailabilityRequests();
      if (!rows.length) setListViewState("empty"); else { setListViewState("ready"); renderCustomerList(); }
    } catch (err) { console.error(err); setListViewState("error"); }
  }

  function customerRowHtml(c) {
    return `
      <div class="cu-customer-row" data-customer-id="${c.id}" tabindex="0" role="button" aria-label="View ${escapeHtml(c.name)}">
        <div class="cu-avatar">${initials(c.name)}</div>
        <div class="cu-row-main">
          <div class="cu-row-name">${escapeHtml(c.name)} <span class="cu-badge ${statusBadgeClass(c.status)}">${escapeHtml(c.status)}</span></div>
          <div class="cu-row-meta">${escapeHtml(c.relationship_label)} · ${escapeHtml(c.module_name)} · ${escapeHtml(c.number)}</div>
        </div>
        <div class="cu-row-contact"><div>${escapeHtml(c.email || "")}</div><div>${escapeHtml(c.phone || "")}</div></div>
        <div class="cu-row-tags">
          ${c.connection_status ? `<span class="cu-badge ${connectionBadgeClass(c.connection_status)}">${escapeHtml(c.connection_status)}</span>` : `<span class="cu-badge cu-badge-neutral">No connection</span>`}
          ${c.has_account ? `<span class="cu-badge cu-badge-info">Has account</span>` : ""}
        </div>
      </div>`;
  }
  function renderCustomerList() { els.customerList.innerHTML = state.customers.map(customerRowHtml).join(""); }

  function renderAvailabilityRequests() {
    const requests = state.availabilityRequests;
    els.availabilityQueue.hidden = requests.length === 0;
    els.availabilityCount.textContent = String(requests.length);
    els.availabilityList.innerHTML = requests.map(request => {
      const created = request.created_at ? new Date(request.created_at).toLocaleString() : "Recently";
      const unitLabel = `${request.property_name} · ${request.unit_type} · Unit ${request.unit_number}`;
      return `
        <article class="cu-request-row">
          <span class="cu-request-icon" aria-hidden="true"><i class="fa-solid fa-house-circle-check"></i></span>
          <div class="cu-request-main">
            <div class="cu-request-name">${escapeHtml(request.requester_name)} <span class="cu-badge cu-badge-warn">Ready to assign</span></div>
            <div class="cu-request-meta">${escapeHtml(request.requester_phone)} · ${escapeHtml(request.requester_email)} · Requested ${escapeHtml(created)}</div>
            <div class="cu-request-unit">${escapeHtml(unitLabel)} · KES ${escapeHtml(Number(request.rent || 0).toLocaleString())} / month</div>
          </div>
          <div class="cu-request-actions">
            <button type="button" class="cu-btn cu-btn-primary cu-btn-sm" data-request-assign="${escapeHtml(request.id)}" ${request.can_assign ? "" : "disabled"}>Assign to requested unit</button>
            <button type="button" class="cu-btn cu-btn-secondary cu-btn-sm" data-request-cancel="${escapeHtml(request.id)}" ${request.can_cancel ? "" : "disabled"}>Cancel request</button>
          </div>
        </article>`;
    }).join("");
  }

  function openAvailabilityAssignmentForm(request) {
    const form = newFormState();
    form.step = "details";
    form.customer_type = "tenant";
    form.module_id = state.meta.modules.find(module => module.id === "mod-property")?.id || null;
    form.availabilityRequestId = request.id;
    form.name = request.requester_name;
    form.email = request.requester_email || "";
    form.phone = request.requester_phone || "";
    form.requesterHasAccount = Boolean(request.has_verified_account);
    form.property_id = request.property_id;
    form.unit_id = request.unit_id;
    form.rent = String(request.rent ?? "");
    form.properties = [{ id: request.property_id, name: request.property_name, policy_configured: true }];
    form.units = [{
      id: request.unit_id,
      unit_number: request.unit_number,
      unit_type: request.unit_type,
      rent: request.rent,
      is_assignable: request.can_assign,
    }];
    state.form = form;
    els.formTitle.textContent = `Assign ${request.requester_name}`;
    renderFormStep();
    showOverlayAndModal(els.formOverlay, els.formModal);
  }

  async function cancelAvailabilityRequest(request) {
    openConfirm(
      "Cancel this rental request?",
      `This will close ${request.requester_name}'s request for ${request.property_name}, unit ${request.unit_number}, and notify them in the mobile app.`,
      "Cancel request",
      async () => {
        await apiSend(`/api/availability-requests/${encodeURIComponent(request.id)}/cancel`, "POST");
        showToast("Rental request cancelled.", "success");
        await loadCustomers();
      },
    );
  }

  function onSearchInput() {
    clearTimeout(state.searchDebounceTimer);
    state.searchDebounceTimer = setTimeout(() => { state.filters.q = els.searchInput.value.trim(); loadCustomers(); }, 350);
  }
  function onFilterChange() {
    state.filters.module_id = els.filterModule.value; state.filters.status = els.filterStatus.value;
    state.filters.connection_status = els.filterConnection.value; state.filters.has_account = els.filterAccount.value;
    loadCustomers();
  }
  function onSortChange() { state.filters.sort = els.sort.value; loadCustomers(); }

  // -----------------------------------------------------------------------
  // DETAIL DRAWER
  // -----------------------------------------------------------------------
  async function openDrawer(customerId) {
    state.selectedCustomerId = customerId;
    showOverlayAndModal(els.drawerOverlay, els.drawer);
    els.drawerBody.innerHTML = `<p class="cu-muted">Loading…</p>`;
    try { renderDrawer(await apiGet(`/${customerId}`)); }
    catch (err) { els.drawerBody.innerHTML = `<p class="cu-muted">Unable to load this record.</p>`; }
  }
  function closeDrawer() {
    const trigger = state.selectedCustomerId ? root.querySelector(`.cu-customer-row[data-customer-id="${state.selectedCustomerId}"]`) : null;
    hideOverlayAndModal(els.drawerOverlay, els.drawer, trigger);
    state.selectedCustomerId = null;
  }

  function renderDrawer(c) {
    els.drawerName.textContent = c.name;
    els.drawerSub.textContent = `${c.relationship_label} · ${c.module_name} · ${c.number}`;
    els.statusToggleBtn.textContent = c.status === "Active" ? "Deactivate" : "Reactivate";

    const extraRows = (c.extra_field_schema || []).map(f => {
      const val = c.extra_fields[f.name];
      const display = f.type === "checkbox" ? (val ? "Yes" : "No") : val;
      return dlRow(f.label, display);
    }).join("");

    let connectionSection;
    if (!c.connection) {
      connectionSection = `
        <div class="cu-section"><h3 class="cu-section-title">Connection</h3>
          <p class="cu-muted" style="margin-bottom:8px;">No connection is being tracked for this record yet.</p>
          <button type="button" class="cu-btn cu-btn-secondary cu-btn-sm" data-action="start-connection">Start connection</button>
        </div>`;
    } else {
      const connActions = [];
      if (c.account) {
        connActions.push(`<button type="button" class="cu-btn cu-btn-secondary cu-btn-sm" data-action="unlink-account">Unlink account</button>`);
      }
      if (c.connection.status === "Active") connActions.push(`<button type="button" class="cu-btn cu-btn-secondary cu-btn-sm" data-action="conn-suspend">Suspend</button>`);
      if (c.connection.status === "Suspended" || c.connection.status === "Revoked") connActions.push(`<button type="button" class="cu-btn cu-btn-secondary cu-btn-sm" data-action="conn-reactivate">Reactivate</button>`);
      if (c.connection.status !== "Revoked") connActions.push(`<button type="button" class="cu-btn cu-btn-secondary cu-btn-sm" data-action="conn-revoke">Revoke</button>`);

      connectionSection = `
        <div class="cu-section"><h3 class="cu-section-title">Connection</h3>
          <div class="cu-dl">
            ${dlRow("Status", c.connection.status)}
            ${dlRow("Relationship type", c.connection.relationship_type)}
            ${dlRow("Connected", c.connection.created_at)}
          </div>
          ${!c.account ? `<p class="cu-muted" style="margin-top:8px;">The person will connect through an organization invitation code when mobile linking is enabled. No login account is created here.</p>` : ""}
          <div style="display:flex; gap:8px; flex-wrap:wrap; margin-top:8px;">${connActions.join("")}</div>
        </div>`;
    }

    const accountSection = c.account ? `
      <div class="cu-section"><h3 class="cu-section-title">Linked account</h3>
        <div class="cu-dl">${dlRow("Name", c.account.name)}${dlRow("Email", c.account.email)}${dlRow("Phone", c.account.phone)}</div>
        <p class="cu-muted" style="margin-top:6px;">This login account can receive notifications, documents, and (where enabled) make payments — it does not grant internal business permissions.</p>
      </div>` : "";

    els.drawerBody.innerHTML = `
      <div class="cu-section"><h3 class="cu-section-title">${escapeHtml(c.relationship_label)} details</h3>
        <div class="cu-dl">
          ${dlRow("Name", c.name)}
          ${dlRow("Number", c.number)}
          ${dlRow("Email", c.email)}
          ${dlRow("Phone", c.phone)}
          ${extraRows}
        </div>
      </div>
      ${connectionSection}
      ${accountSection}
    `;

    root.querySelector('[data-action="start-connection"]')?.addEventListener("click", () => onStartConnection(c.id));
    root.querySelector('[data-action="link-account"]')?.addEventListener("click", () => openLinkModal(c.id));
    root.querySelector('[data-action="unlink-account"]')?.addEventListener("click", () => onUnlinkAccount(c.id));
    root.querySelector('[data-action="conn-suspend"]')?.addEventListener("click", () => onConnectionAction(c.id, "suspend"));
    root.querySelector('[data-action="conn-reactivate"]')?.addEventListener("click", () => onConnectionAction(c.id, "reactivate"));
    root.querySelector('[data-action="conn-revoke"]')?.addEventListener("click", () => onConnectionAction(c.id, "revoke"));
  }

  async function onStartConnection(customerId) {
    try { await apiSend(`/${customerId}/connection/invite`, "POST"); showToast("Connection started.", "success"); openDrawer(customerId); loadCustomers(); }
    catch (err) { showToast(err.message || "Unable to start connection.", "error"); }
  }
  async function onUnlinkAccount(customerId) {
    try { await apiSend(`/${customerId}/connection/unlink`, "POST"); showToast("Account unlinked.", "success"); openDrawer(customerId); loadCustomers(); }
    catch (err) { showToast(err.message || "Unable to unlink.", "error"); }
  }
  async function onConnectionAction(customerId, action) {
    try { await apiSend(`/${customerId}/connection/${action}`, "POST"); showToast("Connection updated.", "success"); openDrawer(customerId); loadCustomers(); }
    catch (err) { showToast(err.message || "Unable to update connection.", "error"); }
  }
  async function onToggleStatus() {
    const c = await apiGet(`/${state.selectedCustomerId}`);
    const newStatus = c.status === "Active" ? "Inactive" : "Active";
    try { await apiSend(`/${c.id}/status`, "POST", { status: newStatus }); showToast(`Status set to ${newStatus}.`, "success"); openDrawer(c.id); loadCustomers(); }
    catch (err) { showToast(err.message || "Unable to update status.", "error"); }
  }
  function onOpenDeleteConfirm() {
    openConfirm("Delete this record?",
      "If this record has a connection, it will be deactivated instead of removed — the connection and any account history are preserved. Records with no connection yet are removed outright.",
      "Delete", async () => {
        await apiSend(`/${state.selectedCustomerId}/delete`, "POST");
        showToast("Record removed.", "success");
        closeDrawer(); loadCustomers();
      });
  }

  function openConfirm(title, body, actionLabel, onConfirm) {
    els.confirmTitle.textContent = title; els.confirmBody.textContent = body; els.confirmActionBtn.textContent = actionLabel;
    state.pendingConfirm = onConfirm;
    showOverlayAndModal(els.confirmOverlay, els.confirmModal);
  }
  function closeConfirm() {
    hideOverlayAndModal(els.confirmOverlay, els.confirmModal, root.querySelector('[data-action="open-delete-confirm"]'));
    state.pendingConfirm = null;
  }
  async function onConfirmAction() {
    if (state.pendingConfirm) { try { await state.pendingConfirm(); } catch (err) { showToast(err.message || "Action failed.", "error"); return; } }
    closeConfirm();
  }

  // =========================================================================
  // LINK EXISTING ACCOUNT MODAL (used both from the drawer and the Add wizard)
  // =========================================================================
  function openLinkModal(customerId) {
    state.linkPicker = { customerId, selectedUserId: null };
    els.linkSearchInput.value = "";
    els.linkResults.innerHTML = `<p class="cu-muted">Start typing to search.</p>`;
    els.linkConfirmBtn.disabled = true;
    showOverlayAndModal(els.linkOverlay, els.linkModal);
  }
  function closeLinkModal() {
    hideOverlayAndModal(els.linkOverlay, els.linkModal, null);
    state.linkPicker = null;
  }
  let linkSearchDebounce = null;
  function onLinkSearchInput() {
    clearTimeout(linkSearchDebounce);
    linkSearchDebounce = setTimeout(async () => {
      const q = els.linkSearchInput.value.trim();
      if (!q) { els.linkResults.innerHTML = `<p class="cu-muted">Start typing to search.</p>`; return; }
      const results = await apiGet(`/api/users/search?q=${encodeURIComponent(q)}`);
      els.linkResults.innerHTML = results.length
        ? results.map(u => `<div class="cu-pick-row" data-user-id="${u.id}"><span>${escapeHtml(u.name)}</span><span class="cu-muted">${escapeHtml(u.email)}</span></div>`).join("")
        : `<p class="cu-muted">No matching accounts found.</p>`;
      els.linkResults.querySelectorAll("[data-user-id]").forEach(row => row.addEventListener("click", () => {
        state.linkPicker.selectedUserId = Number(row.dataset.userId);
        els.linkResults.querySelectorAll(".cu-pick-row").forEach(r => r.classList.toggle("selected", r === row));
        els.linkConfirmBtn.disabled = false;
      }));
    }, 300);
  }
  async function onConfirmLink() {
    const lp = state.linkPicker;
    if (!lp || !lp.selectedUserId) return;
    if (lp.customerId) {
      try {
        await apiSend(`/${lp.customerId}/connection/link`, "POST", { existing_user_id: lp.selectedUserId });
        showToast("Account linked.", "success");
        closeLinkModal();
        openDrawer(lp.customerId);
        loadCustomers();
      } catch (err) { showToast(err.message || "Unable to link account.", "error"); }
    } else if (lp.onPicked) {
      lp.onPicked(lp.selectedUserId);
      closeLinkModal();
    }
  }

  // =========================================================================
  // ADD / EDIT CUSTOMER
  // =========================================================================
  function newFormState() {
    const now = new Date();
    const localDate = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    return {
      mode: "add", customerId: null, step: "type", customer_type: "", module_id: null,
      name: "", email: "", phone: "", property_id: "", unit_id: "", start_date: localDate,
      rent: "", properties: [], units: [], unit_error: "", policy: null, account_setup: "none",
    };
  }

  function formSteps() {
    const f = state.form;
    if (f.availabilityRequestId) return ["details", "review"];
    return f.mode === "edit" ? ["details"] : ["type", "property", "details", "account", "review"];
  }
  function currentStepIndex() { return formSteps().indexOf(state.form.step); }

  function openAddCustomerForm() {
    state.form = newFormState();
    state.form.module_id = state.meta.modules[0]?.id || null;
    if (userHandoff && root.dataset.handoffCustomerType === "tenant") {
      state.form.customer_type = "tenant";
    }
    els.formTitle.textContent = "Add customer";
    renderFormStep();
    showOverlayAndModal(els.formOverlay, els.formModal);
  }
  function openEditCustomerForm(c) {
    state.form = {
      mode: "edit", customerId: c.id, step: "details", module_id: c.module_id,
      name: c.name, email: c.email || "", phone: c.phone || "",
      property_name: c.property_name || "", unit_number: c.unit_number || "",
      extra_fields: { ...c.extra_fields },
    };
    els.formTitle.textContent = `Edit ${c.relationship_label.toLowerCase()}`;
    renderFormStep();
    showOverlayAndModal(els.formOverlay, els.formModal);
  }
  function closeForm() {
    if (userHandoff && !returningToUsersWizard) { returnToUsersWizard(null); return; }
    hideOverlayAndModal(els.formOverlay, els.formModal, root.querySelector('[data-action="open-add-customer"], [data-action="edit-customer"]'));
    state.form = null;
  }

  function renderFormStep() {
    const f = state.form;
    const steps = formSteps();
    const idx = currentStepIndex();
    els.formStepLabel.textContent = steps.length > 1 ? `Step ${idx + 1} of ${steps.length}` : "";
    els.formStepLabel.hidden = steps.length <= 1;
    els.formBackBtn.textContent = idx === 0 ? "Cancel" : "Back";
    els.formNextBtn.textContent = idx === steps.length - 1
      ? (f.mode === "edit" ? "Save changes" : f.availabilityRequestId ? "Assign tenant" : "Create tenant")
      : (f.step === "type" ? "Continue" : f.step === "property" ? "Continue to tenant details" : "Next");
    els.formNextBtn.disabled = false;

    if (f.step === "type") return renderFormTypeStep();
    if (f.step === "property") return renderFormPropertyStep();
    if (f.step === "details") return renderFormDetailsStep();
    if (f.step === "account") return renderFormAccountStep();
    if (f.step === "review") return renderFormReviewStep();
  }

  function renderFormTypeStep() {
    const f = state.form;
    els.formBody.innerHTML = `
      <p class="cu-step-intro">Choose the kind of customer you’re adding.</p>
      <div class="cu-choice-grid cu-choice-grid-single">
        <button type="button" class="cu-choice-card ${f.customer_type === "tenant" ? "selected" : ""}" data-customer-type="tenant" aria-pressed="${f.customer_type === "tenant"}">
          <span class="cu-choice-icon" aria-hidden="true"><i class="fa-solid fa-house-user"></i></span>
          <span class="cu-choice-copy"><span class="name">Tenant</span><span class="desc">A person renting a unit in one of your properties</span></span>
          <i class="fa-solid fa-circle-check cu-choice-check" aria-hidden="true"></i>
        </button>
      </div>
      <p class="cu-muted cu-coming-soon">Retail customers and guests will be available in a future release.</p>
    `;
    const choice = els.formBody.querySelector("[data-customer-type='tenant']");
    choice.addEventListener("click", () => {
      f.customer_type = "tenant";
      f.module_id = state.meta.modules.find(module => module.id === "mod-property")?.id || null;
      renderFormTypeStep();
    });
    els.formNextBtn.disabled = f.customer_type !== "tenant" || !f.module_id;
  }

  async function renderFormPropertyStep() {
    const f = state.form;
    els.formBody.innerHTML = `<p class="cu-muted">Loading properties and unit occupancy…</p>`;
    try {
      f.properties = await apiGet("/api/properties");
    } catch (err) {
      els.formBody.innerHTML = `<p class="cu-muted">${escapeHtml(err.message || "Unable to load properties.")}</p>`;
      els.formNextBtn.disabled = true;
      return;
    }
    if (!f.properties.some(property => property.id === f.property_id)) {
      f.property_id = "";
      f.unit_id = "";
      f.units = [];
      f.unit_error = "";
    }
    renderPropertyChoices();
    els.formNextBtn.disabled = !f.property_id || !f.unit_id;
    const selectedProperty = f.properties.find(property => property.id === f.property_id);
    if (selectedProperty) {
      if (f.units.length || !selectedProperty.unit_count) renderUnitChoices();
      else loadFormUnits(f).then(renderUnitChoices);
    }
  }

  function renderPropertyChoices() {
    const f = state.form;
    const selectedProperty = f.properties.find(property => property.id === f.property_id);
    els.formBody.innerHTML = `
      <p class="cu-step-intro">Choose a property. Its units will expand below with their current occupancy.</p>
      <div class="cu-property-list">
        ${f.properties.length ? f.properties.map(property => `
          <button type="button" class="cu-property-choice ${property.id === f.property_id ? "selected" : ""}" data-property-id="${escapeHtml(property.id)}" aria-expanded="${property.id === f.property_id}">
            <span class="cu-property-icon" aria-hidden="true"><i class="fa-regular fa-building"></i></span>
            <span class="cu-property-copy"><strong>${escapeHtml(property.name)}</strong><small>${property.unit_count} ${property.unit_count === 1 ? "unit" : "units"}</small></span>
            <span class="cu-property-availability">${property.available_units} vacant</span>
            <i class="fa-solid fa-chevron-down cu-property-chevron" aria-hidden="true"></i>
          </button>
        `).join("") : `<div class="cu-notice">No properties are available yet. Add a property and its units in Property Management first.</div>`}
      </div>
      ${selectedProperty ? `
        <section class="cu-unit-panel" aria-live="polite">
          <div class="cu-unit-panel-heading">
            <div><h3>${escapeHtml(selectedProperty.name)} units</h3><p class="cu-muted">${selectedProperty.policy_configured ? "Choose a vacant unit to continue." : "Lease policies must be configured before a tenant can be assigned."}</p></div>
            <span class="cu-occupancy-legend"><span class="cu-dot cu-dot-vacant"></span> Vacant <span class="cu-dot cu-dot-occupied"></span> Occupied</span>
          </div>
          ${!selectedProperty.policy_configured ? `<div class="cu-notice cu-notice-warn">Set up this property’s lease policies before assigning a tenant. Unit occupancy is still shown below.</div>` : ""}
          <div id="cuUnitChoices" class="cu-unit-grid"><p class="cu-muted">Loading units…</p></div>
        </section>` : ""}
    `;
    els.formBody.querySelectorAll("[data-property-id]").forEach(button => {
      button.addEventListener("click", async () => {
        const propertyId = button.dataset.propertyId;
        if (f.property_id === propertyId) return;
        f.property_id = propertyId;
        f.unit_id = "";
        f.rent = "";
        f.units = [];
        f.unit_error = "";
        renderPropertyChoices();
        await loadFormUnits(f);
        renderUnitChoices();
      });
    });
  }

  function renderUnitChoices() {
    const f = state.form;
    const container = $("cuUnitChoices");
    if (!container) return;
    const selectedProperty = f.properties.find(property => property.id === f.property_id);
    if (!f.units.length) {
      container.innerHTML = `<p class="cu-muted">${escapeHtml(f.unit_error || (selectedProperty?.unit_count ? "No units found for this property." : "Add units to this property before assigning a tenant."))}</p>`;
      els.formNextBtn.disabled = true;
      return;
    }
    container.innerHTML = f.units.map(unit => {
      const selected = f.unit_id === unit.id;
      const status = unit.status || "vacant";
      const statusLabel = status.replaceAll("_", " ");
      const occupiedDescription = unit.occupant_name ? `Occupied by ${unit.occupant_name}` : `Currently ${statusLabel}`;
      const disabled = !unit.is_assignable;
      return `
        <button type="button" class="cu-unit-choice ${selected ? "selected" : ""} ${disabled ? "unavailable" : ""}" data-unit-id="${escapeHtml(unit.id)}" ${disabled ? "disabled" : ""} aria-pressed="${selected}">
          <span class="cu-unit-status ${disabled ? "occupied" : "vacant"}"><span class="cu-dot"></span>${escapeHtml(statusLabel)}</span>
          <strong>${escapeHtml(unit.building_name ? `${unit.building_name} · ${unit.unit_number}` : unit.unit_number)}</strong>
          <span class="cu-unit-type">${escapeHtml(unit.unit_type)}</span>
          <span class="cu-unit-rent">KES ${escapeHtml(Number(unit.rent || 0).toLocaleString())}<small> / month</small></span>
          ${disabled ? `<span class="cu-unit-occupant">${escapeHtml(occupiedDescription)}</span>` : `<span class="cu-unit-occupant">Available to let</span>`}
        </button>`;
    }).join("");
    container.querySelectorAll("[data-unit-id]").forEach(button => {
      button.addEventListener("click", () => {
        f.unit_id = button.dataset.unitId;
        const unit = f.units.find(item => item.id === f.unit_id);
        f.rent = String(unit?.rent ?? "");
        renderUnitChoices();
        els.formNextBtn.disabled = !f.unit_id;
      });
    });
    els.formNextBtn.disabled = !f.unit_id;
  }

  async function renderFormDetailsStep() {
    const f = state.form;
    const module = getModule(f.module_id);
    if (!module) { els.formBody.innerHTML = `<p class="cu-muted">Tenant creation is not enabled for this organization.</p>`; els.formNextBtn.disabled = true; return; }

    if (f.mode === "edit") {
      els.formBody.innerHTML = `
        <fieldset class="cu-fieldset">
          <legend class="cu-section-title">Tenant details</legend>
          <div class="cu-field-row">
            <label class="cu-field"><span>Tenant name *</span><input type="text" id="cuFieldName" value="${escapeHtml(f.name)}" required></label>
            <label class="cu-field"><span>Tenant number</span><input type="text" value="${escapeHtml(state.customers.find(c => c.id === f.customerId)?.number || "")}" disabled></label>
          </div>
          <div class="cu-field-row">
            <label class="cu-field"><span>Email</span><input type="email" id="cuFieldEmail" value="${escapeHtml(f.email)}"></label>
            <label class="cu-field"><span>Phone</span><input type="tel" id="cuFieldPhone" value="${escapeHtml(f.phone)}"></label>
          </div>
          <p class="cu-muted">Current assignment: ${escapeHtml([f.property_name, f.unit_number].filter(Boolean).join(" · ") || "No active lease")}</p>
        </fieldset>`;
    } else {
      const property = f.properties.find(item => item.id === f.property_id);
      const unit = f.units.find(item => item.id === f.unit_id);
      const requestNote = f.availabilityRequestId
        ? `<div class="cu-notice"><strong>Confirmed mobile request</strong><p class="cu-muted">This customer and requested unit will be assigned together. Their contact details are kept from the original request.</p></div>`
        : "";
      els.formBody.innerHTML = `<p class="cu-muted">Loading property lease policy…</p>`;
      try {
        f.policy = await fetch(`/real-estate/api/properties/${encodeURIComponent(f.property_id)}/policies`).then(async response => {
          const json = await response.json();
          if (!response.ok || json.status === "error") throw new Error(json.message || "Unable to load lease policy.");
          return json.data;
        });
      } catch (err) {
        els.formBody.innerHTML = `<p class="cu-muted">${escapeHtml(err.message || "Unable to load lease policy.")}</p>`;
        els.formNextBtn.disabled = true;
        return;
      }
      if (!unit || !unit.is_assignable || !property?.policy_configured || !f.policy?.configured) {
        els.formBody.innerHTML = `<div class="cu-notice cu-notice-warn">This unit is no longer available for a new lease. Go back and choose a vacant unit.</div>`;
        els.formNextBtn.disabled = true;
        return;
      }
      els.formBody.innerHTML = `
        <fieldset class="cu-fieldset">
          <legend class="cu-section-title">Tenant information</legend>
          ${requestNote}
          <div class="cu-selection-summary"><i class="fa-solid fa-house" aria-hidden="true"></i><span><strong>${escapeHtml(property.name)} · ${escapeHtml(unit.unit_number)}</strong><small>${escapeHtml(unit.unit_type)}${unit.building_name ? ` · ${escapeHtml(unit.building_name)}` : ""}</small></span>${f.availabilityRequestId ? `<span class="cu-badge cu-badge-warn">Requested unit</span>` : `<button type="button" class="cu-text-button" data-action="change-unit">Change</button>`}</div>
          <div class="cu-field-row">
            <label class="cu-field"><span>Tenant name *</span><input type="text" id="cuFieldName" value="${escapeHtml(f.name)}" ${f.availabilityRequestId ? "readonly" : ""} required></label>
            <label class="cu-field"><span>Phone *</span><input type="tel" id="cuFieldPhone" value="${escapeHtml(f.phone)}" ${f.availabilityRequestId ? "readonly" : ""} required></label>
          </div>
          <div class="cu-field-row">
            <label class="cu-field"><span>Email</span><input type="email" id="cuFieldEmail" value="${escapeHtml(f.email)}" ${f.availabilityRequestId ? "readonly" : ""}></label>
            <label class="cu-field"><span>Lease start date *</span><input type="date" id="cuFieldStartDate" value="${escapeHtml(f.start_date)}" required></label>
          </div>
          <label class="cu-field"><span>Monthly rent (KES) *</span><input type="number" id="cuFieldRent" min="0" step="0.01" value="${escapeHtml(f.rent)}" required></label>
          <div class="cu-policy-preview" id="cuLeasePolicyPreview"></div>
          <p class="cu-muted">The property’s move-in rent and deposit rules will be applied when the active lease is created.</p>
        </fieldset>`;
      $("cuFieldStartDate").addEventListener("input", () => { f.start_date = $("cuFieldStartDate").value; refreshCustomerLeasePreview(); validateTenantForm(); });
      $("cuFieldRent").addEventListener("input", () => { f.rent = $("cuFieldRent").value; refreshCustomerLeasePreview(); validateTenantForm(); });
      els.formBody.querySelector('[data-action="change-unit"]')?.addEventListener("click", () => {
        f.step = "property";
        renderFormStep();
      });
      refreshCustomerLeasePreview();
    }

    $("cuFieldName").addEventListener("input", (e) => f.name = e.target.value);
    $("cuFieldEmail").addEventListener("input", (e) => f.email = e.target.value);
    $("cuFieldPhone").addEventListener("input", (e) => { f.phone = e.target.value; validateTenantForm(); });
    $("cuFieldName").addEventListener("input", validateTenantForm);
    validateTenantForm();
  }

  async function loadFormUnits(form, selectedUnitId) {
    const container = $("cuUnitChoices");
    if (!container) return;
    container.innerHTML = `<p class="cu-muted">Loading units and occupancy…</p>`;
    if (!form.property_id) {
      form.units = [];
      return;
    }
    try {
      form.unit_error = "";
      form.units = await apiGet(`/api/properties/${encodeURIComponent(form.property_id)}/units`);
      if (selectedUnitId && form.units.some(unit => unit.id === selectedUnitId && unit.is_assignable)) {
        form.unit_id = selectedUnitId;
      } else if (!form.units.some(unit => unit.id === form.unit_id && unit.is_assignable)) {
        form.unit_id = "";
      }
    } catch (err) {
      form.units = [];
      form.unit_error = err.message || "Unable to load units.";
    }
  }

  function refreshCustomerLeasePreview() {
    const preview = $("cuLeasePolicyPreview");
    if (!preview || !state.form?.policy?.configuration) return;
    const f = state.form;
    const configuration = f.policy.configuration;
    const rent = Number(f.rent) || 0;
    const startParts = String(f.start_date || "").split("-").map(Number);
    const firstMonthPolicy = configuration.mid_month_rent || {};
    let firstMonth = rent;
    let rentRule = "full monthly rent";
    if (firstMonthPolicy.mode === "no_rent") {
      firstMonth = 0;
      rentRule = "no first-month rent";
    } else if (firstMonthPolicy.mode === "fixed_amount") {
      firstMonth = Number(firstMonthPolicy.fixed_amount) || 0;
      rentRule = "fixed first-month amount";
    } else if (firstMonthPolicy.mode !== "full_month" && startParts.length === 3 && startParts.every(Number)) {
      const lastDay = new Date(Date.UTC(startParts[0], startParts[1], 0)).getUTCDate();
      firstMonth = Math.round((rent / 30 * Math.max(1, Math.min(30, lastDay - startParts[2] + 1))) * 100) / 100;
      rentRule = "prorated first-month rent";
    }
    const depositPolicy = configuration.deposit || {};
    const deposit = depositPolicy.mode === "none" ? 0
      : depositPolicy.mode === "fixed_amount" ? Number(depositPolicy.fixed_amount) || 0
        : rent;
    const unit = f.units.find(item => item.id === f.unit_id);
    const serviceCharge = Number(unit?.service_charge) || 0;
    const total = Math.round((firstMonth + deposit + serviceCharge) * 100) / 100;
    const money = amount => `KES ${amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    preview.innerHTML = `
      <strong>Property move-in policy</strong>
      <span>${escapeHtml(rentRule)}: ${escapeHtml(money(firstMonth))} · Deposit: ${escapeHtml(money(deposit))}${serviceCharge ? ` · Service charge: ${escapeHtml(money(serviceCharge))}` : ""}</span>
      <b>Estimated due at move-in: ${escapeHtml(money(total))}</b>`;
  }

  function validateTenantForm() {
    const f = state.form;
    if (!f) return;
    if (f.mode === "edit") {
      els.formNextBtn.disabled = !f.name?.trim();
      return;
    }
    if (f.step === "type") {
      els.formNextBtn.disabled = f.customer_type !== "tenant" || !f.module_id;
    } else if (f.step === "property") {
      els.formNextBtn.disabled = !f.property_id || !f.units.some(unit => unit.id === f.unit_id && unit.is_assignable);
    } else if (f.step === "details") {
      els.formNextBtn.disabled = !(
        f.module_id && f.property_id && f.unit_id && f.name.trim() && f.phone.trim() &&
        f.start_date && f.rent !== "" && Number.isFinite(Number(f.rent)) && Number(f.rent) >= 0
      );
    } else {
      els.formNextBtn.disabled = false;
    }
  }

  function renderFormAccountStep() {
    const f = state.form;
    if (userHandoff) {
      f.account_setup = "none";
      f.existing_user_id = null;
      els.formBody.innerHTML = `<div class="cu-notice"><strong>No login account will be created.</strong><p class="cu-muted">This business relationship can later be connected to the UOMS mobile app using an organization invitation code. Code generation and delivery are not enabled yet.</p></div>`;
      return;
    }
    els.formBody.innerHTML = `
      <p class="cu-muted" style="margin-bottom:10px;">Choose whether to stage a mobile-app invitation. This does not create an internal login account.</p>
      <div class="cu-toggle-row">
        <button type="button" class="cu-toggle-btn ${f.account_setup === "none" ? "active" : ""}" data-setup="none">No mobile connection yet</button>
        <button type="button" class="cu-toggle-btn ${f.account_setup === "invite" ? "active" : ""}" data-setup="invite">Prepare mobile invitation</button>
      </div>
      <div id="cuAccountSetupBody"></div>
    `;
    root.querySelectorAll("[data-setup]").forEach(btn => btn.addEventListener("click", () => { f.account_setup = btn.dataset.setup; f.existing_user_id = null; renderFormStep(); }));

    const body = $("cuAccountSetupBody");
    if (f.account_setup === "none") {
      body.innerHTML = `<p class="cu-muted">No mobile connection will be tracked yet. You can prepare an invitation from this record later.</p>`;
    } else if (f.account_setup === "invite") {
      body.innerHTML = `<p class="cu-muted">A pending mobile connection will be staged. Invitation-code generation and delivery are not enabled yet.</p>`;
    }
  }

  function renderFormReviewStep() {
    const f = state.form;
    const module = getModule(f.module_id);
    const property = f.properties.find(item => item.id === f.property_id);
    const unit = f.units.find(item => item.id === f.unit_id);
    const accountLabel = f.availabilityRequestId
      ? (f.requesterHasAccount ? "Verified requester account will connect after assignment" : "No verified mobile account to connect")
      : { none: "No mobile connection yet", invite: "Pending mobile invitation (code not generated)" }[f.account_setup];
    els.formBody.innerHTML = `<div class="cu-dl">
      ${dlRow("Tenant", f.name)}
      ${dlRow("Property", property?.name)}
      ${dlRow("Unit", unit ? [unit.building_name, unit.unit_number].filter(Boolean).join(" · ") : "")}
      ${dlRow("Lease start date", f.start_date)}
      ${dlRow("Monthly rent", f.rent)}
      ${dlRow("Email", f.email)}
      ${dlRow("Phone", f.phone)}
      ${dlRow("Account", accountLabel)}
    </div>`;
  }

  function goFormStep(delta) {
    const steps = formSteps();
    if (delta > 0 && state.form.step === "details" && els.formNextBtn.disabled) {
      showToast(state.form.mode === "edit" ? "Enter the tenant's name." : "Complete the tenant and lease details.", "error");
      return;
    }
    const idx = currentStepIndex() + delta;
    if (idx < 0) { closeForm(); return; }
    if (idx >= steps.length) { submitForm(); return; }
    state.form.step = steps[idx];
    renderFormStep();
  }

  async function submitForm() {
    const f = state.form;
    els.formNextBtn.disabled = true;
    const original = els.formNextBtn.textContent;
    els.formNextBtn.textContent = "Saving…";
    try {
      if (f.mode === "add") {
        const leaseResponse = await fetch(`/real-estate/api/units/${encodeURIComponent(f.unit_id)}/lease`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            tenant_name: f.name.trim(),
            tenant_phone: f.phone.trim(),
            tenant_email: f.email.trim() || null,
            start_date: f.start_date,
            rent: Number(f.rent),
            ...(f.availabilityRequestId ? { availability_request_id: f.availabilityRequestId } : {}),
          }),
        });
        const leaseJson = await leaseResponse.json();
        if (!leaseResponse.ok || leaseJson.status === "error") throw new Error(leaseJson.message || "Unable to create the lease.");
        const created = await apiGet(`/api/by-public-id?public_id=${encodeURIComponent(leaseJson.data.tenant_id)}`);
        let inviteWarning = "";
        if (f.account_setup === "invite") {
          try {
            await apiSend(`/${created.id}/connection/invite`, "POST");
          } catch (err) {
            inviteWarning = ` Tenant and lease were saved, but the mobile connection could not be staged: ${err.message}`;
          }
        }
        if (userHandoff) {
          showToast("Tenant created. Returning to user setup.", "success");
          returnToUsersWizard(created);
          closeForm();
          return;
        }
        showToast(inviteWarning || (f.availabilityRequestId ? "Customer assigned to the requested unit." : "Tenant and active lease created."), inviteWarning ? "error" : "success");
      } else {
        await apiSend(`/${f.customerId}/update`, "POST", {
          name: f.name, email: f.email || null, phone: f.phone || null,
        });
        showToast("Tenant updated.", "success");
      }
      closeForm();
      loadCustomers();
      if (f.mode === "edit" && state.selectedCustomerId) openDrawer(state.selectedCustomerId);
    } catch (err) {
      showToast(err.message || "Unable to save.", "error");
      els.formNextBtn.disabled = false; els.formNextBtn.textContent = original;
    }
  }

  // -----------------------------------------------------------------------
  // EVENT WIRING
  // -----------------------------------------------------------------------
  function wireEvents() {
    els.searchInput.addEventListener("input", onSearchInput);
    [els.filterModule, els.filterStatus, els.filterConnection, els.filterAccount].forEach(el => el.addEventListener("change", onFilterChange));
    els.sort.addEventListener("change", onSortChange);
    els.errorState.querySelector('[data-action="retry-load"]').addEventListener("click", loadCustomers);

    els.customerList.addEventListener("click", (e) => { const row = e.target.closest(".cu-customer-row"); if (row) openDrawer(row.dataset.customerId); });
    els.customerList.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && e.target.classList.contains("cu-customer-row")) { e.preventDefault(); openDrawer(e.target.dataset.customerId); }
    });
    els.availabilityList.addEventListener("click", (event) => {
      const assignButton = event.target.closest("[data-request-assign]");
      if (assignButton && !assignButton.disabled) {
        const request = state.availabilityRequests.find(item => item.id === assignButton.dataset.requestAssign);
        if (request) openAvailabilityAssignmentForm(request);
        return;
      }
      const cancelButton = event.target.closest("[data-request-cancel]");
      if (cancelButton && !cancelButton.disabled) {
        const request = state.availabilityRequests.find(item => item.id === cancelButton.dataset.requestCancel);
        if (request) cancelAvailabilityRequest(request);
      }
    });

    root.querySelector('[data-action="open-add-customer"]').addEventListener("click", openAddCustomerForm);
    root.querySelector('[data-action="edit-customer"]').addEventListener("click", async () => {
      const c = await apiGet(`/${state.selectedCustomerId}`);
      openEditCustomerForm(c);
    });

    els.drawerOverlay.addEventListener("click", closeDrawer);
    root.querySelector('[data-action="close-drawer"]').addEventListener("click", closeDrawer);
    els.statusToggleBtn.addEventListener("click", onToggleStatus);
    root.querySelector('[data-action="open-delete-confirm"]').addEventListener("click", onOpenDeleteConfirm);

    els.formOverlay.addEventListener("click", closeForm);
    root.querySelector('[data-action="close-form"]').addEventListener("click", closeForm);
    els.formBackBtn.addEventListener("click", () => goFormStep(-1));
    els.formNextBtn.addEventListener("click", () => goFormStep(1));

    els.linkOverlay.addEventListener("click", closeLinkModal);
    root.querySelector('[data-action="close-link"]').addEventListener("click", closeLinkModal);
    els.linkSearchInput.addEventListener("input", onLinkSearchInput);
    els.linkConfirmBtn.addEventListener("click", onConfirmLink);

    els.confirmOverlay.addEventListener("click", closeConfirm);
    root.querySelector('[data-action="cancel-confirm"]').addEventListener("click", closeConfirm);
    els.confirmActionBtn.addEventListener("click", onConfirmAction);

    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      if (!els.confirmModal.hidden) closeConfirm();
      else if (!els.linkModal.hidden) closeLinkModal();
      else if (!els.formModal.hidden) closeForm();
      else if (!els.drawer.hidden) closeDrawer();
    });
  }

  // -----------------------------------------------------------------------
  // BOOTSTRAP
  // -----------------------------------------------------------------------
  wireEvents();
  (async function bootstrap() {
    setListViewState("loading");
    try {
      await loadReferenceData();
      if (userHandoff) openAddCustomerForm();
      await loadCustomers();
    }
    catch (err) { console.error(err); setListViewState("error"); }
  })();
}

// Dashboard loader wiring: call initializeCustomers() after loadPage()
// injects this partial into #mainContent, e.g.:
//
//   function loadPage(url, clickedLink) {
//     fetch(url).then(r => r.text()).then(html => {
//       document.getElementById("mainContent").innerHTML = html;
//       if (url.includes("/customers")) initializeCustomers();
//     });
//   }
//
// No DOMContentLoaded listener here on purpose, and no window.location.href
// navigation anywhere above — everything stays inside this modal/drawer
// workflow, same pattern as the Users and Employees pages.

function initializeUsers() {
  const root = document.getElementById("usersPage");
  if (!root) return;
  if (root.dataset.initialized === "true") { loadUsers(); return; }
  root.dataset.initialized = "true";

  // -----------------------------------------------------------------------
  // STATE
  // -----------------------------------------------------------------------
  const state = {
    users: [], meta: null, rolesData: null, permissionsData: null,
    filters: { q: "", status: "all", person_type: "all", module_id: "all", access_type: "all", sort: "date_added" },
    searchDebounceTimer: null,
    selectedUserId: null,
    wizard: null,
    pendingConfirm: null,
    roleOverride: null,     // { mode:'staged'|'live', roleId, role, scopeKey, moduleId, branchId, employeeId }
    scopePicker: null,      // { mode:'wizard'|'manage', employeeId, onApply(scope) }
    manageAccess: null,     // { employeeId, user, tree }
  };

  const $ = (id) => document.getElementById(id);
  const els = {
    searchInput: $("uSearchInput"), filterStatus: $("uFilterStatus"), filterPersonType: $("uFilterPersonType"),
    filterModule: $("uFilterModule"), filterAccessType: $("uFilterAccessType"), sort: $("uSort"),
    loadingState: $("uLoadingState"), errorState: $("uErrorState"), emptyState: $("uEmptyState"), userList: $("uUserList"),

    drawerOverlay: $("uDrawerOverlay"), drawer: $("uUserDrawer"), drawerName: $("uDrawerName"), drawerSub: $("uDrawerSub"),
    drawerBody: $("uDrawerBody"), suspendBtn: $("uSuspendBtn"), deactivateBtn: $("uDeactivateBtn"),

    wizardOverlay: $("uWizardOverlay"), wizardModal: $("uWizardModal"), wizardTitle: $("uWizardTitle"),
    wizardStepLabel: $("uWizardStepLabel"), wizardBody: $("uWizardBody"), wizardBackBtn: $("uWizardBackBtn"), wizardNextBtn: $("uWizardNextBtn"),

    scopeOverlay: $("uScopeOverlay"), scopeModal: $("uScopeModal"), scopeModulesNote: $("uScopeModulesNote"), scopeModulesArea: $("uScopeModulesArea"),

    roleOverrideOverlay: $("uRoleOverrideOverlay"), roleOverrideModal: $("uRoleOverrideModal"),
    roleOverrideTitle: $("uRoleOverrideTitle"), roleOverrideContext: $("uRoleOverrideContext"),
    roleOverrideAssign: $("uRoleOverrideAssign"), roleOverrideChecklist: $("uRoleOverrideChecklist"),

    manageAccessOverlay: $("uManageAccessOverlay"), manageAccessModal: $("uManageAccessModal"),
    manageAccessSub: $("uManageAccessSub"), manageAccessTree: $("uManageAccessTree"),

    customRoleOverlay: $("uCustomRoleOverlay"), customRoleModal: $("uCustomRoleModal"), customRoleForm: $("uCustomRoleForm"),

    confirmOverlay: $("uConfirmOverlay"), confirmModal: $("uConfirmModal"), confirmTitle: $("uConfirmTitle"),
    confirmBody: $("uConfirmBody"), confirmActionBtn: $("uConfirmActionBtn"),

    toast: $("uToast"),
  };

  // -----------------------------------------------------------------------
  // API HELPERS
  // -----------------------------------------------------------------------
  const API_BASE = "/users";
  async function apiGet(path) {
    const res = await fetch(`${API_BASE}${path}`);
    const json = await res.json();
    if (!res.ok || json.status === "error") throw new Error(json.message || "Request failed.");
    return json.data;
  }
  async function apiSend(path, method, body) {
    const res = await fetch(`${API_BASE}${path}`, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    const json = await res.json();
    if (!res.ok || json.status === "error") throw new Error(json.message || "Request failed.");
    return json.data;
  }

  // -----------------------------------------------------------------------
  // OVERLAY / MODAL HELPER — never set aria-hidden on a subtree that still
  // contains the focused element; blur first, hide, then restore focus.
  // -----------------------------------------------------------------------
  function hideOverlayAndModal(overlayEl, modalEl, restoreFocusEl) {
    if (modalEl.contains(document.activeElement)) document.activeElement.blur();
    overlayEl.hidden = true;
    modalEl.hidden = true;
    modalEl.setAttribute("aria-hidden", "true");
    if (restoreFocusEl && typeof restoreFocusEl.focus === "function") restoreFocusEl.focus();
  }
  function showOverlayAndModal(overlayEl, modalEl) {
    overlayEl.hidden = false; modalEl.hidden = false; modalEl.setAttribute("aria-hidden", "false");
  }

  // -----------------------------------------------------------------------
  // TOAST / FORMAT HELPERS
  // -----------------------------------------------------------------------
  let toastTimer = null;
  function showToast(message, kind) {
    els.toast.textContent = message;
    els.toast.className = "u-toast" + (kind ? ` u-toast-${kind}` : "");
    els.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { els.toast.hidden = true; }, 2800);
  }
  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str == null ? "" : String(str);
    return div.innerHTML;
  }
  function initials(name) { return (name || "?").split(" ").filter(Boolean).slice(0, 2).map(w => w[0].toUpperCase()).join(""); }
  function humanize(s) { return (s || "").replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase()); }
  function statusBadgeClass(status) {
    return { Active: "u-badge-good", Pending: "u-badge-info", Suspended: "u-badge-warn", Locked: "u-badge-danger", Deactivated: "u-badge-danger" }[status] || "u-badge-neutral";
  }
  function accessBadgeClass(access) {
    return { full_workspace: "u-badge-info", rbac: "u-badge-info", general_viewer: "u-badge-neutral", no_login: "u-badge-neutral" }[access] || "u-badge-neutral";
  }
  function dlRow(label, value) {
    return `<div class="u-dl-row"><div class="u-dl-label">${escapeHtml(label)}</div><div class="u-dl-value">${value === null || value === undefined || value === "" ? "—" : escapeHtml(value)}</div></div>`;
  }
  function populateSelect(selectEl, options, allLabel, keepFirstOption) {
    const current = selectEl.value;
    const firstOpt = keepFirstOption ? selectEl.options[0] : null;
    selectEl.innerHTML = "";
    if (firstOpt) selectEl.appendChild(firstOpt);
    if (allLabel !== null && allLabel !== undefined) {
      const o = document.createElement("option"); o.value = "all"; o.textContent = allLabel; selectEl.appendChild(o);
    }
    options.forEach(opt => { const o = document.createElement("option"); o.value = opt.value; o.textContent = opt.label; selectEl.appendChild(o); });
    if ([...selectEl.options].some(o => o.value === current)) selectEl.value = current;
  }
  function allRolesFlat() {
    const mod = Object.values(state.rolesData.module_roles_by_module).flatMap(g => g.roles);
    return state.rolesData.system_roles.concat(mod, state.rolesData.custom_roles);
  }
  function findRole(roleId) { return allRolesFlat().find(r => String(r.id) === String(roleId)); }

  // -----------------------------------------------------------------------
  // LOAD REFERENCE DATA + USERS LIST
  // -----------------------------------------------------------------------
  async function loadReferenceData() {
    const [meta, rolesData, permissionsData] = await Promise.all([apiGet("/api/meta"), apiGet("/roles"), apiGet("/permissions")]);
    state.meta = meta; state.rolesData = rolesData; state.permissionsData = permissionsData;
    populateSelect(els.filterStatus, meta.statuses.map(s => ({ value: s, label: s })), "All statuses");
    populateSelect(els.filterPersonType, meta.person_types.map(t => ({ value: t.value, label: t.label })), "All person types");
    populateSelect(els.filterModule, meta.modules.map(m => ({ value: m.id, label: m.name })), "All modules");
    populateSelect(els.filterAccessType, meta.access_types.map(t => ({ value: t, label: humanize(t) })), "All access types");
  }

  function setListViewState(view) {
    els.loadingState.hidden = view !== "loading"; els.errorState.hidden = view !== "error";
    els.emptyState.hidden = view !== "empty"; els.userList.hidden = view !== "ready";
  }

  async function loadUsers() {
    setListViewState("loading");
    try {
      const p = new URLSearchParams();
      if (state.filters.q) p.set("q", state.filters.q);
      if (state.filters.status !== "all") p.set("status", state.filters.status);
      if (state.filters.person_type !== "all") p.set("person_type", state.filters.person_type);
      if (state.filters.module_id !== "all") p.set("module_id", state.filters.module_id);
      if (state.filters.access_type !== "all") p.set("access_type", state.filters.access_type);
      p.set("sort", state.filters.sort);
      const users = await apiGet(`/api?${p.toString()}`);
      state.users = users;
      if (!users.length) setListViewState("empty"); else { setListViewState("ready"); renderUserList(); }
    } catch (err) { console.error(err); setListViewState("error"); }
  }

  function userRowHtml(u) {
    const ownerClass = u.is_initial_workspace_owner ? " u-user-row-owner" : "";
    return `
      <div class="u-user-row${ownerClass}" data-user-id="${u.id}" tabindex="0" role="button" aria-label="View ${escapeHtml(u.name)}${u.is_initial_workspace_owner ? ", initial workspace owner" : ""}">
        <div class="u-avatar${u.is_initial_workspace_owner ? " u-avatar-owner" : ""}">${initials(u.name)}</div>
        <div class="u-row-main">
          <div class="u-row-name">${escapeHtml(u.name)} ${u.is_initial_workspace_owner ? '<span class="u-owner-badge">Workspace owner</span>' : ""}<span class="u-badge ${statusBadgeClass(u.status)}">${escapeHtml(u.status)}</span></div>
          <div class="u-row-meta">${escapeHtml(u.person_type_label)} · ${escapeHtml(u.relationship)}</div>
        </div>
        <div class="u-row-contact"><div>${escapeHtml(u.email || "")}</div><div>${escapeHtml(u.phone || "")}</div></div>
        <div class="u-row-tags"><span class="u-badge ${accessBadgeClass(u.access_type)}">${humanize(u.access_type)}</span></div>
      </div>`;
  }
  function renderUserList() { els.userList.innerHTML = state.users.map(userRowHtml).join(""); }

  function onSearchInput() {
    clearTimeout(state.searchDebounceTimer);
    state.searchDebounceTimer = setTimeout(() => { state.filters.q = els.searchInput.value.trim(); loadUsers(); }, 350);
  }
  function onFilterChange() {
    state.filters.status = els.filterStatus.value; state.filters.person_type = els.filterPersonType.value;
    state.filters.module_id = els.filterModule.value; state.filters.access_type = els.filterAccessType.value;
    loadUsers();
  }
  function onSortChange() { state.filters.sort = els.sort.value; loadUsers(); }

  // -----------------------------------------------------------------------
  // USER DETAIL DRAWER
  // -----------------------------------------------------------------------
  async function openDrawer(userId) {
    state.selectedUserId = userId;
    showOverlayAndModal(els.drawerOverlay, els.drawer);
    els.drawerBody.innerHTML = `<p class="u-muted">Loading…</p>`;
    try { renderDrawer(await apiGet(`/${userId}`)); }
    catch (err) { els.drawerBody.innerHTML = `<p class="u-muted">Unable to load this user.</p>`; }
  }
  function closeDrawer() {
    const trigger = state.selectedUserId ? root.querySelector(`.u-user-row[data-user-id="${state.selectedUserId}"]`) : null;
    hideOverlayAndModal(els.drawerOverlay, els.drawer, trigger);
    state.selectedUserId = null;
  }

  function renderDrawer(u) {
    els.drawerName.textContent = u.name;
    els.drawerSub.textContent = `${u.person_type_label} · ${u.relationship}`;
    els.suspendBtn.textContent = u.status === "Suspended" ? "Unsuspend" : "Suspend";
    els.deactivateBtn.textContent = u.status === "Deactivated" ? "Reactivate" : "Deactivate";
    [els.suspendBtn, els.deactivateBtn, root.querySelector('[data-action="open-delete-confirm"]')].forEach(button => {
      button.disabled = !!u.is_initial_workspace_owner;
      button.title = u.is_initial_workspace_owner
        ? "The initial workspace owner cannot be changed here."
        : "";
    });

    const connectionSection = u.business_connection ? `
      <div class="u-section"><h3 class="u-section-title">Business connection</h3>
        <div class="u-dl">${dlRow("Status", humanize(u.business_connection.status))}${dlRow("Connected", u.business_connection.connected_at)}</div>
        <p class="u-muted" style="margin-top:6px;">This account can receive notifications, documents, and (where enabled) make payments — it does not grant internal business permissions.</p>
      </div>` : "";
    const accessLabel = u.is_initial_workspace_owner
      ? "Initial workspace owner"
      : u.access_type === "rbac"
        ? "Role-based access"
        : "No assigned roles";
    const assignedRoles = (u.access?.roles || []).map(role => role.role_name);
    const effectivePermissions = u.access?.effective_permission_codes || [];

    els.drawerBody.innerHTML = `
      ${u.is_initial_workspace_owner ? `<div class="u-owner-notice" id="uOwnerNotice">
        <span class="u-owner-notice-icon" aria-hidden="true">★</span>
        <div><strong>Initial workspace owner</strong><p>This account is the root of this organization. It cannot be suspended, deactivated, or deleted here. Workspace deletion will be handled in Profile or Settings.</p></div>
      </div>` : ""}
      <div class="u-section"><h3 class="u-section-title">Account</h3>
        <div class="u-dl">${dlRow("Login email", u.email)}${dlRow("Password", u.password_status)}${dlRow("Phone", u.phone)}${dlRow("Status", u.status)}${dlRow("Last login", u.last_login ? u.last_login.replace("T", " ") : "Never")}</div>
      </div>
      <div class="u-section"><h3 class="u-section-title">Person</h3>
        <div class="u-dl">${dlRow("Type", u.person_type_label)}${dlRow("Relationship", u.relationship)}</div>
      </div>
      <div class="u-section"><h3 class="u-section-title">Workspace access</h3>
        <div class="u-dl">${dlRow("Workspace status", u.is_initial_workspace_owner ? "Initial workspace owner" : "Workspace member")}${dlRow("Current access", accessLabel)}${dlRow("Assigned roles", assignedRoles.join(", "))}${dlRow("Effective permissions", effectivePermissions.join(", "))}</div>
        ${u.person_id && !u.is_initial_workspace_owner ? `<button type="button" class="u-btn u-btn-secondary" data-action="manage-user-access">Manage role access</button>` : ""}
      </div>
      ${connectionSection}
      <div class="u-section"><h3 class="u-section-title">Security</h3>
        <div class="u-dl">${dlRow("Email verified", u.email_verified ? "Yes" : "No")}${dlRow("Phone verified", u.phone_verified ? "Yes" : "No")}${dlRow("Two-factor", u.two_factor_enabled ? "Enabled" : "Disabled")}</div>
      </div>
    `;
    root.querySelector('[data-action="manage-user-access"]')?.addEventListener("click", () => {
      openManageAccess(u).catch(err => showToast(err.message || "Unable to load role access.", "error"));
    });
  }

  // -----------------------------------------------------------------------
  // SUSPEND / DEACTIVATE / DELETE
  // -----------------------------------------------------------------------
  function openConfirm(title, body, actionLabel, onConfirm) {
    els.confirmTitle.textContent = title; els.confirmBody.textContent = body; els.confirmActionBtn.textContent = actionLabel;
    state.pendingConfirm = onConfirm;
    showOverlayAndModal(els.confirmOverlay, els.confirmModal);
  }
  function closeConfirm() {
    hideOverlayAndModal(els.confirmOverlay, els.confirmModal, root.querySelector('[data-action="open-delete-confirm"]'));
    state.pendingConfirm = null;
  }
  async function onConfirmAction() {
    if (state.pendingConfirm) {
      try { await state.pendingConfirm(); } catch (err) { showToast(err.message || "Action failed.", "error"); return; }
    }
    closeConfirm();
  }
  async function onToggleSuspend() {
    const u = await apiGet(`/${state.selectedUserId}`);
    if (u.is_initial_workspace_owner) {
      showToast("The initial workspace owner cannot be suspended here.", "error");
      return;
    }
    try {
      if (u.status === "Suspended") { await apiSend(`/${u.id}/deactivate`, "POST", { reactivate: true }); showToast("User unsuspended.", "success"); }
      else { await apiSend(`/${u.id}/suspend`, "POST"); showToast("User suspended.", "success"); }
      openDrawer(u.id); loadUsers();
    } catch (err) { showToast(err.message || "Unable to update status.", "error"); }
  }
  async function onToggleDeactivate() {
    const u = await apiGet(`/${state.selectedUserId}`);
    if (u.is_initial_workspace_owner) {
      showToast("The initial workspace owner cannot be deactivated here.", "error");
      return;
    }
    try {
      await apiSend(`/${u.id}/deactivate`, "POST", { reactivate: u.status === "Deactivated" });
      showToast(u.status === "Deactivated" ? "User reactivated." : "User deactivated.", "success");
      openDrawer(u.id); loadUsers();
    } catch (err) { showToast(err.message || "Unable to update status.", "error"); }
  }
  function onOpenDeleteConfirm() {
    const user = state.users.find(item => String(item.id) === String(state.selectedUserId));
    if (user?.is_initial_workspace_owner) {
      showToast("Workspace deletion will be handled in Profile or Settings.", "error");
      return;
    }
    openConfirm("Delete this login account?",
      "Deleting this login account does not delete the associated employee, customer, supplier, tenant, transactions, leases, or other business records.",
      "Delete account", async () => {
        await apiSend(`/${state.selectedUserId}/delete`, "POST");
        showToast("User account deleted.", "success");
        closeDrawer(); loadUsers();
      });
  }

  // =========================================================================
  // ACCESS TREE — shared renderer for the wizard (staged) and Manage Access
  // (live). ctx = {
  //   mode: 'staged'|'live', scope, employeeId,
  //   getContext(roleId, scopeKey, moduleId, branchId) -> {granted:[],denied:[]} | null (null = not assigned)
  //   onToggleRole(role, scopeKey, moduleId, branchId, nowChecked) -> Promise
  //   onOpenOverride(role, scopeKey, moduleId, branchId)
  // }
  // =========================================================================

  function contextKey(scopeKey, moduleId, branchId) {
    if (scopeKey === "ORG") return "ORG";
    if (scopeKey === "MODULE") return `MODULE:${moduleId}`;
    return `BRANCH:${moduleId}:${branchId}`;
  }

  function renderAccessTree(container, ctx) {
    const enabledModuleIds = state.meta.modules.map(m => m.id);
    let html = `<div class="u-tree">`;

    // --- System: always first, always ORG, never scoped ---
    const systemRoles = state.rolesData.system_roles.concat(
      state.rolesData.custom_roles.filter(role => !role.module_id)
    );
    html += treeNodeHtml("system", "System", "Organization-wide permissions (Finance, People, Reports…)", () =>
      systemRoles.filter(r => r.code !== "owner").map(r => roleRowHtml(r, ctx, "ORG", null, null)).join(""));

    // --- Modules ---
    const modulesToShow = ctx.scope.type === "organization"
      ? state.meta.modules
      : state.meta.modules.filter(m => (ctx.scope.modules || {})[m.id]);

    modulesToShow.forEach(m => {
      const group = state.rolesData.module_roles_by_module[m.id];
      if (!group) return;
      const branchSel = ctx.scope.type === "resource" ? (ctx.scope.modules[m.id].branches || []) : [];
      const roles = group.roles.filter(r => r.code !== "owner");

      if (ctx.scope.type === "organization" || branchSel.length === 0) {
        const scopeKey = ctx.scope.type === "organization" ? "ORG" : "MODULE";
        const sub = ctx.scope.type === "organization" ? "Organization-wide" : "Whole module (all operating units)";
        html += treeNodeHtml(`module-${m.id}`, m.name, sub, () =>
          roles.map(r => roleRowHtml(r, ctx, scopeKey, m.id, null)).join(""));
      } else {
        html += treeNodeHtml(`module-${m.id}`, m.name, `${branchSel.length} operating unit(s) selected`, () =>
          branchSel.map(b => treeNodeHtml(`branch-${m.id}-${b.id}`, b.name, "", () =>
            roles.map(r => roleRowHtml(r, ctx, "BRANCH", m.id, b.id)).join(""), true)).join(""));
      }
    });

    html += `</div>`;
    container.innerHTML = html;
    wireTreeEvents(container, ctx);
  }

  function treeNodeHtml(key, label, sub, childrenFn, indent) {
    return `
      <div class="u-tree-node ${indent ? "u-tree-branch" : ""}" data-node-key="${key}">
        <div class="u-tree-header" data-toggle>
          <span class="u-tree-caret">▸</span>
          <span class="u-tree-label">${escapeHtml(label)}</span>
          ${sub ? `<span class="u-tree-sub">${escapeHtml(sub)}</span>` : ""}
        </div>
        <div class="u-tree-children ${indent ? "" : ""}" hidden>${childrenFn()}</div>
      </div>`;
  }

  function roleRowHtml(role, ctx, scopeKey, moduleId, branchId) {
    const current = ctx.getContext(role.id, scopeKey, moduleId, branchId);
    const checked = !!current;
    const overrideCount = current ? (current.granted.length + current.denied.length) : 0;
    return `
      <div class="u-tree-role-row" data-role-id="${role.id}" data-scope-key="${scopeKey}" data-module-id="${moduleId || ""}" data-branch-id="${branchId || ""}">
        <input type="checkbox" data-role-checkbox ${checked ? "checked" : ""}>
        <span class="u-tree-role-name" data-role-click>${escapeHtml(role.name)}</span>
        <span class="u-tree-role-desc">${escapeHtml(role.description || "")}</span>
        ${overrideCount ? `<span class="u-override-badge">${overrideCount} custom</span>` : ""}
      </div>`;
  }

  function wireTreeEvents(container, ctx) {
    container.querySelectorAll("[data-toggle]").forEach(header => {
      header.addEventListener("click", () => {
        const children = header.nextElementSibling;
        const caret = header.querySelector(".u-tree-caret");
        const willOpen = children.hidden;
        children.hidden = !willOpen;
        caret.classList.toggle("open", willOpen);
      });
    });
    container.querySelectorAll(".u-tree-role-row").forEach(row => {
      const roleId = row.dataset.roleId, scopeKey = row.dataset.scopeKey;
      const moduleId = row.dataset.moduleId || null, branchId = row.dataset.branchId ? Number(row.dataset.branchId) : null;
      const role = findRole(roleId);
      const checkbox = row.querySelector("[data-role-checkbox]");
      checkbox.addEventListener("click", (e) => e.stopPropagation());
      checkbox.addEventListener("change", async () => {
        try {
          await ctx.onToggleRole(role, scopeKey, moduleId, branchId, checkbox.checked);
        } catch (err) {
          checkbox.checked = !checkbox.checked;
          showToast(err.message || "Unable to update role.", "error");
        }
      });
      row.querySelector("[data-role-click]").addEventListener("click", () => ctx.onOpenOverride(role, scopeKey, moduleId, branchId));
    });
  }

  function scopeSummaryText(scope) {
    if (!scope || scope.type === "organization") return "Whole organization";
    const modIds = Object.keys(scope.modules || {});
    if (!modIds.length) return "No scope chosen yet";
    const branchCount = modIds.reduce((sum, id) => sum + (scope.modules[id].branches || []).length, 0);
    return `${modIds.length} module(s)${branchCount ? `, ${branchCount} operating unit(s)` : " (all units in selected module(s))"}`;
  }

  // =========================================================================
  // SCOPE MODAL (shared)
  // =========================================================================

  async function openScopeModal({ mode, employeeId, currentScope, onApply }) {
    state.scopePicker = { mode, employeeId, onApply, scope: currentScope ? JSON.parse(JSON.stringify(currentScope)) : { type: null } };
    const sp = state.scopePicker;

    root.querySelectorAll("#uScopeModal [data-scope-choice]").forEach(btn =>
      btn.classList.toggle("active", sp.scope.type === btn.dataset.scopeChoice));
    els.scopeModulesArea.hidden = sp.scope.type !== "resource";
    els.scopeModulesNote.hidden = true;

    let moduleOptions = state.meta.modules;
    if (mode === "manage" && employeeId) {
      try {
        const res = await apiGet(`/access/${employeeId}/modules-in-use`);
        if (!res.fallback_to_all) {
          moduleOptions = res.modules_in_use;
          els.scopeModulesNote.hidden = false;
          els.scopeModulesNote.textContent = "Showing only modules this employee already operates in.";
        }
      } catch (err) {
        showToast(`Could not load this employee’s current modules. Showing enabled modules instead. ${err.message}`, "error");
      }
    }
    sp.moduleOptions = moduleOptions;

    try {
      await renderScopeModulesArea();
    } catch (err) {
      showToast(`Unable to load operating units. ${err.message}`, "error");
    }
    showOverlayAndModal(els.scopeOverlay, els.scopeModal);
  }

  async function renderScopeModulesArea() {
    const sp = state.scopePicker;
    if (!sp.scope.modules) sp.scope.modules = {};
    els.scopeModulesArea.innerHTML = sp.moduleOptions.map(m => {
      const picked = !!sp.scope.modules[m.id];
      const branches = picked ? (sp.scope.modules[m.id].branches || []) : [];
      return `
        <div class="u-module-pick-card" data-module-id="${m.id}">
          <label class="u-module-pick-header">
            <input type="checkbox" data-module-checkbox ${picked ? "checked" : ""}>
            <span style="font-weight:600;">${escapeHtml(m.name)}</span>
          </label>
          <div class="u-module-pick-branches" ${picked ? "" : "hidden"} data-branches-wrap></div>
        </div>`;
    }).join("") || `<p class="u-muted">No modules available.</p>`;

    for (const m of sp.moduleOptions) {
      const card = els.scopeModulesArea.querySelector(`[data-module-id="${m.id}"]`);
      const checkbox = card.querySelector("[data-module-checkbox]");
      const branchesWrap = card.querySelector("[data-branches-wrap]");

      checkbox.addEventListener("change", async () => {
        if (checkbox.checked) {
          sp.scope.modules[m.id] = { branches: [] };
          branchesWrap.hidden = false;
          await renderBranchesFor(m.id, branchesWrap);
        } else {
          delete sp.scope.modules[m.id];
          branchesWrap.hidden = true;
          branchesWrap.innerHTML = "";
        }
      });
      if (checkbox.checked) await renderBranchesFor(m.id, branchesWrap);
    }
  }

  async function renderBranchesFor(moduleId, branchesWrap) {
    const sp = state.scopePicker;
    const data = await apiGet(`/scopes/${moduleId}`);
    const selected = new Set((sp.scope.modules[moduleId].branches || []).map(b => b.id));
    branchesWrap.innerHTML = `<p class="u-muted" style="margin:0 0 4px;">Select multiple operating units, or leave all unchecked to apply to every unit in this module.</p>` +
      data.resources.map(r => `<label><input type="checkbox" value="${r.id}" ${selected.has(r.id) ? "checked" : ""}> ${escapeHtml(r.name)}</label>`).join("");
    branchesWrap.querySelectorAll("input[type=checkbox]").forEach(cb => {
      cb.addEventListener("change", () => {
        const current = sp.scope.modules[moduleId].branches || [];
        if (cb.checked) {
          sp.scope.modules[moduleId].branches = [...current, { id: Number(cb.value), name: data.resources.find(r => r.id === Number(cb.value)).name }];
        } else {
          sp.scope.modules[moduleId].branches = current.filter(b => b.id !== Number(cb.value));
        }
      });
    });
  }

  function onScopeChoiceClick(e) {
    const btn = e.target.closest("[data-scope-choice]");
    if (!btn) return;
    state.scopePicker.scope.type = btn.dataset.scopeChoice;
    root.querySelectorAll("#uScopeModal [data-scope-choice]").forEach(b => b.classList.toggle("active", b === btn));
    els.scopeModulesArea.hidden = state.scopePicker.scope.type !== "resource";
  }

  function closeScopeModal() {
    hideOverlayAndModal(els.scopeOverlay, els.scopeModal, null);
    state.scopePicker = null;
  }

  function onApplyScope() {
    const sp = state.scopePicker;
    if (!sp.scope.type) { showToast("Choose whole organization or a specific scope.", "error"); return; }
    if (sp.scope.type === "resource" && Object.keys(sp.scope.modules || {}).length === 0) {
      showToast("Select at least one module for a specific scope.", "error"); return;
    }
    const applied = sp.scope;
    const onApply = sp.onApply;
    closeScopeModal();
    onApply(applied);
  }

  // =========================================================================
  // ROLE OVERRIDE MODAL (shared)
  // =========================================================================

  function permissionGroups(permissions) {
    const byCode = new Map(permissions.map(permission => [permission.code, permission]));
    const childCodes = new Set();
    const groups = [];

    permissions.forEach(permission => {
      const separator = permission.code.lastIndexOf(".");
      if (separator < 0 || permission.code.slice(separator + 1) === "view") return;
      const parentCode = `${permission.code.slice(0, separator)}.view`;
      if (!byCode.has(parentCode)) return;
      let group = groups.find(item => item.parent.code === parentCode);
      if (!group) {
        group = { parent: byCode.get(parentCode), children: [] };
        groups.push(group);
      }
      group.children.push(permission);
      childCodes.add(permission.code);
    });

    const groupedCodes = new Set(groups.map(group => group.parent.code));
    const standalone = permissions.filter(permission =>
      !childCodes.has(permission.code) && !groupedCodes.has(permission.code)
    );
    return { groups, standalone };
  }

  function permissionChecklistHtml(permissions, isChecked, isDefault = () => false) {
    const { groups, standalone } = permissionGroups(permissions);
    const checkboxHtml = permission => {
      const checked = isChecked(permission);
      const defaultLabel = isDefault(permission) ? ' <span class="u-muted">(default)</span>' : "";
      return `<label><input type="checkbox" value="${escapeHtml(permission.code)}"${isDefault(permission) ? ' data-default="1"' : ' data-default="0"'} ${checked ? "checked" : ""}> ${escapeHtml(permission.name)}${defaultLabel}</label>`;
    };
    const groupedHtml = groups.map(group => `
      <div class="u-permission-group" data-permission-group="${escapeHtml(group.parent.code)}">
        ${checkboxHtml(group.parent)}
        <div class="u-permission-children" data-permission-children="${escapeHtml(group.parent.code)}" hidden>
          ${group.children.map(checkboxHtml).join("")}
        </div>
      </div>
    `).join("");
    const standaloneHtml = standalone.map(checkboxHtml).join("");
    return groupedHtml + standaloneHtml;
  }

  function syncPermissionDependencies(container) {
    container.querySelectorAll("[data-permission-group]").forEach(group => {
      const parent = group.querySelector('input[type="checkbox"]');
      const children = group.querySelector("[data-permission-children]");
      if (!parent || !children) return;
      children.hidden = !parent.checked;
      children.querySelectorAll('input[type="checkbox"]').forEach(input => {
        input.disabled = !parent.checked;
        if (!parent.checked) input.checked = false;
      });
    });
  }

  function bindPermissionDependencySync(container) {
    if (container.dataset.permissionDependencySync === "true") return;
    container.addEventListener("change", event => {
      if (event.target.matches('input[type="checkbox"]')) syncPermissionDependencies(container);
    });
    container.dataset.permissionDependencySync = "true";
  }

  async function openRoleOverrideModal({ mode, role, scopeKey, moduleId, branchId, employeeId, getCurrent, onSave }) {
    state.roleOverride = { mode, role, scopeKey, moduleId, branchId, employeeId, onSave };
    els.roleOverrideTitle.textContent = role.name;
    const moduleName = moduleId ? (state.meta.modules.find(m => m.id === moduleId) || {}).name : null;
    const branchName = state.scopePicker && branchId ? null : null;
    els.roleOverrideContext.textContent = scopeKey === "ORG" ? "Organization-wide" : scopeKey === "MODULE" ? `${moduleName} — whole module` : `${moduleName} — specific operating unit`;

    const assignedContext = getCurrent();
    const current = assignedContext || { granted: [], denied: [] };
    els.roleOverrideAssign.checked = !!assignedContext || mode === "staged";

    const catalogData = await apiGet(`/roles/${role.id}/permission-catalog`);
    const baseline = new Set(catalogData.baseline_codes);
    const denied = new Set(current.denied);
    const granted = new Set(current.granted);

    els.roleOverrideChecklist.innerHTML = permissionChecklistHtml(catalogData.catalog, p => {
      const isDefault = baseline.has(p.code);
      return isDefault ? !denied.has(p.code) : granted.has(p.code);
    }, p => baseline.has(p.code)) || `<p class="u-muted">No permissions defined for this scope.</p>`;
    syncPermissionDependencies(els.roleOverrideChecklist);
    bindPermissionDependencySync(els.roleOverrideChecklist);

    showOverlayAndModal(els.roleOverrideOverlay, els.roleOverrideModal);
  }

  function closeRoleOverrideModal() {
    const shouldRefreshWizard = state.roleOverride?.mode === "staged";
    hideOverlayAndModal(els.roleOverrideOverlay, els.roleOverrideModal, null);
    state.roleOverride = null;
    if (shouldRefreshWizard && state.wizard) renderWizardTree();
  }

  async function onSaveRoleOverride() {
    const ro = state.roleOverride;
    const assign = els.roleOverrideAssign.checked;
    const granted = [], denied = [];
    els.roleOverrideChecklist.querySelectorAll("input[type=checkbox]").forEach(cb => {
      const isDefault = cb.dataset.default === "1";
      if (isDefault && !cb.checked) denied.push(cb.value);
      if (!isDefault && cb.checked) granted.push(cb.value);
    });
    try {
      await ro.onSave({ assign, granted, denied });
      closeRoleOverrideModal();
    } catch (err) {
      showToast(err.message || "Unable to save.", "error");
    }
  }

  // =========================================================================
  // ADD USER WIZARD
  // =========================================================================

  function newWizardState() {
    return {
      step: "who", person_type: null, customer_type: null, mode: null, existing_person_id: null, existing_person_name: null, new_person: {},
      account: { name: "", email: "", phone: "", password: "", password_confirm: "" },
      access_type: "general_viewer",
      scope: { type: null },
      roleSelections: {},      // role_id -> { role, contexts: { [contextKey]: {scope_key, module_id, branch_id, granted, denied} } }
      general_role_id: null,
    };
  }

  function wizardSteps() {
    const w = state.wizard;
    if (!w.person_type) return ["who"];
    if (w.person_type === "general") return ["who", "account", "access", "review"];
    if (w.person_type === "employee") return ["who", "person", "account", "access", "review"];
    return ["who", "person", "account", "connection", "review"];
  }

  function openAddUserWizard() {
    state.wizard = newWizardState();
    renderWizardStep();
    showOverlayAndModal(els.wizardOverlay, els.wizardModal);
  }
  function closeWizard() {
    hideOverlayAndModal(els.wizardOverlay, els.wizardModal, root.querySelector('[data-action="open-add-user"]'));
    state.wizard = null;
  }
  function startEmployeeHandoff() {
    try {
      window.sessionStorage.setItem("usersWizardHandoff", JSON.stringify(state.wizard));
    } catch (err) {
      showToast("Unable to save this setup step before opening the employee form.", "error");
      return;
    }
    hideOverlayAndModal(els.wizardOverlay, els.wizardModal, null);
    state.wizard = null;
    window.loadPage("/employees/?user_handoff=1", null, "employees");
  }
  function startSupplierHandoff() {
    try {
      window.sessionStorage.setItem("usersWizardHandoff", JSON.stringify(state.wizard));
    } catch (err) {
      showToast("Unable to save this setup step before opening the supplier form.", "error");
      return;
    }
    hideOverlayAndModal(els.wizardOverlay, els.wizardModal, null);
    state.wizard = null;
    window.loadPage("/suppliers/?user_handoff=1", null, "suppliers");
  }
  function startCustomerHandoff() {
    const customerType = state.wizard.customer_type;
    try {
      window.sessionStorage.setItem("usersWizardHandoff", JSON.stringify(state.wizard));
    } catch (err) {
      showToast("Unable to save this setup step before opening the customer form.", "error");
      return;
    }
    hideOverlayAndModal(els.wizardOverlay, els.wizardModal, null);
    state.wizard = null;
    window.loadPage(`/customers/?user_handoff=1&customer_type=${encodeURIComponent(customerType || "")}`, null, "customers");
  }
  function currentStepIndex() { return wizardSteps().indexOf(state.wizard.step); }
  function goStep(delta) {
    const steps = wizardSteps();
    const idx = currentStepIndex() + delta;
    if (idx < 0) { closeWizard(); return; }
    if (idx >= steps.length) { submitWizard(); return; }
    state.wizard.step = steps[idx];
    renderWizardStep();
  }

  async function renderWizardStep() {
    const w = state.wizard;
    const steps = wizardSteps();
    const idx = currentStepIndex();
    els.wizardStepLabel.textContent = `Step ${idx + 1} of ${steps.length}`;
    els.wizardBackBtn.textContent = idx === 0 ? "Cancel" : "Back";
    els.wizardNextBtn.textContent = idx === steps.length - 1
      ? (["supplier", "customer"].includes(w.person_type) ? "Finish" : "Create User")
      : "Next";
    els.wizardNextBtn.disabled = false;

    if (w.step === "who") return renderWizardWho();
    if (w.step === "person") return renderWizardPerson();
    if (w.step === "account") return renderWizardAccount();
    if (w.step === "access") return renderWizardAccess();
    if (w.step === "connection") return renderWizardConnection();
    if (w.step === "review") return renderWizardReview();
  }

  function renderWizardWho() {
    const w = state.wizard;
    els.wizardTitle.textContent = ["supplier", "customer"].includes(w.person_type) ? "Which person should connect?" : "Who is this user?";
    els.wizardBody.innerHTML = `
      <div class="u-choice-grid">
        ${state.meta.person_types.map(t => `
          <button type="button" class="u-choice-card ${w.person_type === t.value ? "selected" : ""}" data-person-type="${t.value}">
            <div class="name">${escapeHtml(t.label)}</div><div class="desc">${escapeHtml(t.help)}</div>
          </button>`).join("")}
      </div>
      ${w.person_type === "customer" ? `
        <label class="u-field" style="margin-top:12px;"><span>Which kind of customer?</span>
          <select id="uWizardCustomerType">${state.meta.customer_types.map(t => `<option value="${t.value}" ${w.customer_type === t.value ? "selected" : ""}>${escapeHtml(t.label)}</option>`).join("")}</select>
        </label>` : ""}
    `;
    root.querySelectorAll("[data-person-type]").forEach(card => card.addEventListener("click", () => {
      w.person_type = card.dataset.personType;
      w.customer_type = w.person_type === "customer" ? (state.meta.customer_types[0]?.value || null) : null;
      renderWizardStep();
    }));
    $("uWizardCustomerType")?.addEventListener("change", (e) => {
      if (w.customer_type !== e.target.value) {
        w.mode = null;
        w.existing_person_id = null;
        w.existing_person_name = null;
      }
      w.customer_type = e.target.value;
    });
    els.wizardNextBtn.disabled = !w.person_type;
  }

  async function renderWizardPerson() {
    const w = state.wizard;
    els.wizardTitle.textContent = "Person details";
    const lookupType = w.person_type === "customer" ? w.customer_type : w.person_type;
    els.wizardBody.innerHTML = `
      <div class="u-toggle-row">
        <button type="button" class="u-toggle-btn ${w.mode === "existing" ? "active" : ""}" data-mode="existing">${w.person_type === "employee" ? "Link Existing Employee" : `Link Existing ${humanize(w.person_type)}`}</button>
        <button type="button" class="u-toggle-btn ${w.mode === "new" ? "active" : ""}" data-mode="new">${w.person_type === "employee" ? "Create New Employee" : `Create New ${humanize(w.person_type)}`}</button>
      </div>
      <div id="uPersonModeBody"></div>
    `;
    root.querySelectorAll("[data-mode]").forEach(btn => btn.addEventListener("click", () => { w.mode = btn.dataset.mode; renderWizardStep(); }));

    if (w.mode === "existing") {
      const qs = ["tenant", "retail_customer", "guest"].includes(lookupType) ? `customer?customer_type=${lookupType}` : lookupType;
      const people = await apiGet(`/people/${qs}`);
      const handoffId = root.dataset.createdPersonType === w.person_type ? root.dataset.createdPersonId : "";
      if (w.person_type === "customer" && handoffId && !people.some(person => String(person.id) === String(handoffId))) {
        try {
          const response = await fetch(`/customers/${encodeURIComponent(handoffId)}`);
          const result = await response.json();
          if (!response.ok || result.status === "error") throw new Error(result.message || "Unable to load the customer record.");
          const created = result.data;
          people.push({
            id: created.id,
            name: created.name,
            email: created.email,
            phone: created.phone,
            number: created.number,
            module_id: created.module_id,
            status: created.status,
          });
        } catch (err) {
          showToast(err.message || "Unable to load the created customer.", "error");
        }
      }
      const preselected = people.find(p => String(p.id) === String(w.existing_person_id));
      if (preselected) {
        w.existing_person_name = preselected.name;
        w.account.email = preselected.email || w.account.email;
        w.account.phone = preselected.phone || w.account.phone;
        seedWizardScopeFromEmployee(preselected);
      }
      $("uPersonModeBody").innerHTML = people.length
        ? `${w.person_type === "employee" && root.dataset.createdEmployeeId ? `<div class="u-notice">Employee created. Select this person to continue linking the account.</div>` : ""}${handoffId && w.person_type !== "employee" ? `<div class="u-notice">${humanize(w.person_type)} created. Select this record to continue.</div>` : ""}${people.map(p => `<div class="u-person-pick-row ${w.existing_person_id === String(p.id) ? "selected" : ""}" data-person-id="${p.id}"><span>${escapeHtml(p.name)}${w.person_type === "employee" ? ` <small class="u-muted">· ${escapeHtml(humanize(p.status || "active"))}</small>` : ""}</span><span class="u-muted">${escapeHtml(p.phone || p.email || "")}</span></div>`).join("")}`
        : `<p class="u-muted">${w.person_type === "employee" ? "No unlinked employees are enrolled in this organization yet." : "No unlinked people of this type found."}</p>`;
      root.querySelectorAll("[data-person-id]").forEach(row => row.addEventListener("click", () => {
        w.existing_person_id = String(row.dataset.personId);
        const picked = people.find(p => String(p.id) === w.existing_person_id);
        if (picked) {
          w.existing_person_name = picked.name;
          w.account.email = picked.email || w.account.email;
          w.account.phone = picked.phone || w.account.phone;
          seedWizardScopeFromEmployee(picked);
        }
        renderWizardStep();
      }));
    } else if (w.mode === "new") {
      if (w.person_type === "employee") {
        $("uPersonModeBody").innerHTML = `
          <div class="u-notice">Employee details, employment information, and initial operating-unit assignment are entered in the Employees form. You will return here with the new employee selected.</div>
          <button type="button" class="u-btn u-btn-primary" data-action="create-employee-from-wizard">Create new employee</button>`;
        root.querySelector('[data-action="create-employee-from-wizard"]').addEventListener("click", startEmployeeHandoff);
        els.wizardNextBtn.disabled = true;
        return;
      }
      if (w.person_type === "supplier") {
        $("uPersonModeBody").innerHTML = `
          <div class="u-notice">Create the supplier in the organization’s Suppliers form. You will return here with the saved supplier selected. No login account will be created.</div>
          <button type="button" class="u-btn u-btn-primary" data-action="create-supplier-from-wizard">Create new supplier</button>`;
        root.querySelector('[data-action="create-supplier-from-wizard"]').addEventListener("click", startSupplierHandoff);
        els.wizardNextBtn.disabled = true;
        return;
      }
      if (w.person_type === "customer") {
        $("uPersonModeBody").innerHTML = `
          <div class="u-notice">Create this ${escapeHtml(humanize(w.customer_type || "customer"))} in the Customers form. You will return here with the saved record selected. No login account will be created.</div>
          <button type="button" class="u-btn u-btn-primary" data-action="create-customer-from-wizard">Create new customer</button>`;
        root.querySelector('[data-action="create-customer-from-wizard"]').addEventListener("click", startCustomerHandoff);
        els.wizardNextBtn.disabled = true;
        return;
      }
      const fields = await apiGet(`/person-form/${lookupType}`);
      $("uPersonModeBody").innerHTML = `<div class="u-notice">Generic form — swap for the project's real ${escapeHtml(humanize(lookupType))} form once available.</div>` +
        fields.map(f => {
          if (f.type === "select") {
            return `<label class="u-field"><span>${escapeHtml(f.label)}${f.required ? " *" : ""}</span>
              <select data-new-person-field="${f.name}">${f.options.map(o => `<option value="${escapeHtml(o)}" ${w.new_person[f.name] === o ? "selected" : ""}>${escapeHtml(o)}</option>`).join("")}</select></label>`;
          }
          return `<label class="u-field"><span>${escapeHtml(f.label)}${f.required ? " *" : ""}</span>
            <input type="${f.type}" data-new-person-field="${f.name}" value="${escapeHtml(w.new_person[f.name] || "")}" ${f.required ? "required" : ""}></label>`;
        }).join("");
      root.querySelectorAll("[data-new-person-field]").forEach(input => input.addEventListener("input", (e) => { w.new_person[e.target.dataset.newPersonField] = e.target.value; }));
    }
    els.wizardNextBtn.disabled = !(w.mode === "existing" ? w.existing_person_id : w.mode === "new");
  }

  function seedWizardScopeFromEmployee(employee) {
    if (state.wizard.person_type !== "employee" || !employee.module_id || state.wizard.scope.type || Object.keys(state.wizard.roleSelections).length) return;
    const module = state.meta.modules.find(item => item.id === employee.module_id);
    if (!module) return;
    const branches = employee.unit_id
      ? [{ id: Number(employee.unit_id), name: employee.unit_name || "Selected operating unit" }]
      : [];
    state.wizard.scope = { type: "resource", modules: { [module.id]: { branches } } };
  }

  function renderWizardAccount() {
    const w = state.wizard;
    if (w.person_type === "supplier" || w.person_type === "customer") {
      els.wizardTitle.textContent = "Mobile app invitation";
      els.wizardBody.innerHTML = `
        <div class="u-notice">
          <strong>No login account will be created.</strong>
          <p>The connection will be saved for this organization. The UOMS mobile app invitation code and delivery are not enabled yet.</p>
        </div>
        <div class="u-dl">
          ${dlRow("Selected record", w.existing_person_name || "Choose a record in the previous step")}
          ${dlRow("Email", w.account.email)}
          ${dlRow("Phone", w.account.phone)}
        </div>`;
      els.wizardNextBtn.disabled = !w.existing_person_id;
      return;
    }
    els.wizardTitle.textContent = "Account information";
    els.wizardBody.innerHTML = `
      ${w.person_type === "general" ? `<label class="u-field"><span>Full name *</span><input type="text" id="uWizardName" autocomplete="name" value="${escapeHtml(w.account.name)}" required></label>` : ""}
      <div class="u-field-row">
        <label class="u-field"><span>Login email *</span><input type="email" id="uWizardEmail" autocomplete="username" value="${escapeHtml(w.account.email)}" required></label>
        <label class="u-field"><span>Phone</span><input type="tel" id="uWizardPhone" value="${escapeHtml(w.account.phone)}"></label>
      </div>
      <div class="u-field-row">
        <label class="u-field"><span>Password * (minimum 8 characters)</span><input type="password" id="uWizardPassword" autocomplete="new-password" value="${escapeHtml(w.account.password)}" required></label>
        <label class="u-field"><span>Confirm password *</span><input type="password" id="uWizardPasswordConfirm" autocomplete="new-password" value="${escapeHtml(w.account.password_confirm)}" required></label>
      </div>
      <div class="u-notice">This account will be active immediately and can sign in with the email and password above. Passwords are stored securely and cannot be viewed again.</div>
    `;
    const updateValidity = () => {
      const nameInput = $("uWizardName");
      if (nameInput) w.account.name = nameInput.value;
      w.account.email = $("uWizardEmail").value;
      w.account.phone = $("uWizardPhone").value;
      w.account.password = $("uWizardPassword").value;
      w.account.password_confirm = $("uWizardPasswordConfirm").value;
      const emailValid = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(w.account.email.trim());
      const nameValid = w.person_type !== "general" || w.account.name.trim().length > 0;
      els.wizardNextBtn.disabled = !(
        emailValid &&
        nameValid &&
        w.account.password.length >= 8 &&
        w.account.password === w.account.password_confirm
      );
    };
    $("uWizardName")?.addEventListener("input", updateValidity);
    $("uWizardEmail").addEventListener("input", updateValidity);
    $("uWizardPhone").addEventListener("input", updateValidity);
    $("uWizardPassword").addEventListener("input", updateValidity);
    $("uWizardPasswordConfirm").addEventListener("input", updateValidity);
    updateValidity();
  }

  function renderWizardConnection() {
    const w = state.wizard;
    els.wizardTitle.textContent = "Connection";
    els.wizardBody.innerHTML = `<div class="u-notice">
      <strong>${w.person_type === "supplier" ? "Supplier" : "Customer"} mobile connection</strong>
      <p>This person will not receive internal system permissions or a UOMS login account from this flow. The mobile app will use an invitation code to connect their record to this organization; code generation and delivery will be added later.</p>
    </div>`;
  }

  function renderWizardAccess() {
    const w = state.wizard;
    els.wizardTitle.textContent = "Set user access";
    els.wizardBody.innerHTML = `
      <div class="u-choice-grid">${accessTypeRadioHtml(w.access_type)}</div>
      <div id="uWizardAccessOptions"></div>`;
    els.wizardBody.querySelectorAll('input[name="uAccessType"]').forEach(input => {
      input.addEventListener("change", () => {
        w.access_type = input.value;
        renderWizardAccess();
      });
    });

    const options = $("uWizardAccessOptions");
    if (w.access_type === "general_viewer") {
      options.innerHTML = `<div class="u-notice">
        <strong>Read-only dashboard access</strong>
        <p>This assigns the Viewer role, which grants the dashboard permission only. It does not grant workspace-owner privileges.</p>
      </div>`;
      return;
    }

    options.innerHTML = `
      <div class="u-notice">
        <strong>${w.access_type === "custom" ? "Configure roles and permission exceptions" : "Choose the user's roles"}</strong>
        <p>${w.access_type === "custom"
          ? "Select one or more roles. Open a role name to grant additional permissions or deny its defaults within that scope."
          : "Select one or more roles and scopes. Open a role name to customize its permissions if needed."}</p>
      </div>
      <div class="u-field-row" style="align-items:center;">
        <button type="button" class="u-btn u-btn-secondary" id="uWizardChooseScope">Choose scope</button>
        <span class="u-muted" id="uWizardScopeSummary">${escapeHtml(scopeSummaryText(w.scope))}</span>
      </div>
      <div id="uWizardTreeArea"></div>`;
    $("uWizardChooseScope").addEventListener("click", () => {
      openScopeModal({
        mode: "wizard",
        currentScope: w.scope,
        onApply: scope => {
          w.scope = scope;
          renderWizardAccess();
        },
      });
    });
    if (w.scope.type) renderWizardTree();
  }

  function accessTypeRadioHtml(current) {
    const options = [
      { value: "general_viewer", label: "General system access", desc: "Read-only dashboard access through the Viewer role." },
      { value: "rbac", label: "Employee / role-based access", desc: "Assign system and/or module roles with their standard permissions." },
      { value: "custom", label: "Custom access", desc: "Start from roles, then fine-tune individual permissions." },
    ];
    return options.map(o => `
      <label class="u-field" style="flex-direction:row; align-items:flex-start; gap:8px; border:1px solid var(--u-border); border-radius:8px; padding:10px 12px; ${current === o.value ? "border-color:var(--u-primary); background:var(--u-primary-soft);" : ""}">
        <input type="radio" name="uAccessType" value="${o.value}" ${current === o.value ? "checked" : ""} style="margin-top:2px;">
        <span><span style="display:block; font-weight:600; color:var(--u-text); font-size:13px;">${o.label}</span><span style="font-size:12px;">${o.desc}</span></span>
      </label>`).join("");
  }

  function renderWizardTree() {
    const w = state.wizard;
    const treeCtx = {
      mode: "staged",
      scope: w.scope,
      getContext: (roleId, scopeKey, moduleId, branchId) => {
        const sel = w.roleSelections[roleId];
        if (!sel) return null;
        return sel.contexts[contextKey(scopeKey, moduleId, branchId)] || null;
      },
      onToggleRole: async (role, scopeKey, moduleId, branchId, checked) => {
        if (!w.roleSelections[role.id]) w.roleSelections[role.id] = { role, contexts: {} };
        const key = contextKey(scopeKey, moduleId, branchId);
        if (checked) {
          w.roleSelections[role.id].contexts[key] = { scope_key: scopeKey, module_id: moduleId, branch_id: branchId, granted: [], denied: [] };
        } else {
          delete w.roleSelections[role.id].contexts[key];
          if (Object.keys(w.roleSelections[role.id].contexts).length === 0) delete w.roleSelections[role.id];
        }
      },
      onOpenOverride: (role, scopeKey, moduleId, branchId) => {
        openRoleOverrideModal({
          mode: "staged", role, scopeKey, moduleId, branchId, employeeId: null,
          getCurrent: () => treeCtx.getContext(role.id, scopeKey, moduleId, branchId),
          onSave: async ({ assign, granted, denied }) => {
            if (!w.roleSelections[role.id]) w.roleSelections[role.id] = { role, contexts: {} };
            const key = contextKey(scopeKey, moduleId, branchId);
            if (assign) w.roleSelections[role.id].contexts[key] = { scope_key: scopeKey, module_id: moduleId, branch_id: branchId, granted, denied };
            else { delete w.roleSelections[role.id].contexts[key]; if (Object.keys(w.roleSelections[role.id].contexts).length === 0) delete w.roleSelections[role.id]; }
            renderWizardTree();
          },
        });
      },
    };
    renderAccessTree($("uWizardTreeArea"), treeCtx);
  }

  function renderWizardReview() {
    const w = state.wizard;
    els.wizardTitle.textContent = "Review";
    const personLabel = w.mode === "existing"
      ? (w.existing_person_name || `Existing person (#${w.existing_person_id})`)
      : (w.new_person.name || w.account.name || "New person");
    const accessSummary = ["supplier", "customer"].includes(w.person_type)
      ? "Not applicable; no internal user account is being created."
      : wizardAccessSummary(w);
    els.wizardBody.innerHTML = `<div class="u-dl">
      ${dlRow("Person type", humanize(w.person_type))}
      ${w.customer_type ? dlRow("Customer type", humanize(w.customer_type)) : ""}
      ${dlRow("Person", personLabel)}
      ${dlRow("Email", w.account.email)}
      ${dlRow("Phone", w.account.phone)}
      ${dlRow("Login", ["supplier", "customer"].includes(w.person_type) ? "No internal login; invitation code integration is pending" : "Active login account")}
      ${["supplier", "customer"].includes(w.person_type) ? "" : dlRow("Password", "Set; securely hashed and cannot be viewed again")}
      ${dlRow("Access", accessSummary)}
    </div>`;
  }

  function wizardAccessSummary(w) {
    if (w.access_type === "general_viewer") return "Viewer role — dashboard access only.";
    const roles = Object.values(w.roleSelections);
    if (!roles.length) return "No roles selected — this account will have no application permissions.";
    return roles.map(selection => {
      const contexts = Object.values(selection.contexts);
      const contextLabels = contexts.map(context => {
        if (context.scope_key === "ORG") return "organization-wide";
        const module = state.meta.modules.find(item => item.id === context.module_id);
        const moduleName = module ? module.name : "module";
        if (context.scope_key === "MODULE") return `${moduleName} (all units)`;
        const branch = (w.scope.modules?.[context.module_id]?.branches || [])
          .find(item => Number(item.id) === Number(context.branch_id));
        return `${moduleName} / ${branch?.name || `unit #${context.branch_id}`}`;
      });
      const overrides = contexts.reduce((count, context) =>
        count + (context.granted?.length || 0) + (context.denied?.length || 0), 0);
      return `${selection.role.name}: ${contextLabels.join(", ")}${overrides ? ` (${overrides} permission override(s))` : ""}`;
    }).join("; ");
  }

  async function submitWizard() {
    const w = state.wizard;
    if (w.person_type === "supplier" || w.person_type === "customer") {
      if (!w.existing_person_id) {
        showToast("Select a saved record before continuing.", "error");
        return;
      }
      els.wizardNextBtn.disabled = true;
      const original = els.wizardNextBtn.textContent;
      els.wizardNextBtn.textContent = "Finishing…";
      try {
        await apiSend("/api/mobile-connection", "POST", {
          person_type: w.person_type,
          person_id: w.existing_person_id,
          customer_type: w.person_type === "customer" ? w.customer_type : null,
        });
        showToast("Business connection saved. No login account or invitation code was created or sent.", "success");
        closeWizard();
        loadUsers();
      } catch (err) {
        showToast(err.message || "Unable to stage the mobile connection.", "error");
        els.wizardNextBtn.disabled = false;
        els.wizardNextBtn.textContent = original;
      }
      return;
    }
    const payload = {
      person_type: w.person_type,
      name: w.account.name || null,
      email: w.account.email || null,
      phone: w.account.phone || null,
      password: w.account.password,
      access_type: w.access_type,
    };
    if (w.access_type === "general_viewer") {
      const viewer = state.rolesData.system_roles.find(role => role.code === "viewer");
      if (!viewer) {
        showToast("The Viewer role is unavailable. Refresh roles before creating this account.", "error");
        return;
      }
      payload.role_assignments = [{ role_id: viewer.id, contexts: [{ scope_key: "ORG" }] }];
    } else {
      payload.role_assignments = Object.values(w.roleSelections).map(selection => ({
        role_id: selection.role.id,
        contexts: Object.values(selection.contexts),
      }));
    }
    if (w.mode === "existing") payload.existing_person_id = w.existing_person_id;
    else if (w.mode === "new") payload.new_person = w.new_person;

    els.wizardNextBtn.disabled = true;
    const original = els.wizardNextBtn.textContent;
    els.wizardNextBtn.textContent = "Creating…";
    try {
      await apiSend("/api", "POST", payload);
      showToast("Login account created. The user can sign in with the email and password provided.", "success");
      closeWizard(); loadUsers();
    } catch (err) {
      showToast(err.message || "Unable to create user.", "error");
      els.wizardNextBtn.disabled = false; els.wizardNextBtn.textContent = original;
    }
  }

  // =========================================================================
  // MANAGE ACCESS (existing employee, live)
  // =========================================================================

  async function openManageAccess(user) {
    state.manageAccess = { employeeId: user.person_id, user };
    els.manageAccessSub.textContent = user.name;
    await refreshManageAccessTree();
    showOverlayAndModal(els.manageAccessOverlay, els.manageAccessModal);
  }
  function closeManageAccess() {
    hideOverlayAndModal(els.manageAccessOverlay, els.manageAccessModal, root.querySelector('[data-action="manage-user-access"]'));
    state.manageAccess = null;
    if (state.selectedUserId) openDrawer(state.selectedUserId);
  }

  async function refreshManageAccessTree() {
    const ma = state.manageAccess;
    const data = await apiGet(`/access/${ma.employeeId}`);
    ma.tree = data.tree;

    // Build a synthetic "scope" covering every module currently represented
    // in the live tree, so renderAccessTree shows exactly what already
    // exists — "+ Add role in another module" is how new modules get added.
    const modulesPresent = {};
    data.tree.forEach(roleEntry => {
      roleEntry.contexts.forEach(ctx => {
        if (ctx.module_id) {
          modulesPresent[ctx.module_id] = modulesPresent[ctx.module_id] || { branches: [] };
          if (ctx.scope_key === "BRANCH") {
            const mod = state.meta.modules.find(m => m.id === ctx.module_id);
            modulesPresent[ctx.module_id].branches.push({ id: ctx.branch_id, name: `#${ctx.branch_id}` });
          }
        }
      });
    });
    const liveScope = Object.keys(modulesPresent).length ? { type: "resource", modules: modulesPresent } : { type: "organization" };

    const treeCtx = {
      scope: liveScope,
      getContext: (roleId, scopeKey, moduleId, branchId) => {
        const entry = ma.tree.find(r => String(r.role_id) === String(roleId));
        if (!entry) return null;
        const key = scopeKey === "ORG" ? "ORG" : scopeKey === "MODULE" ? "MODULE" : "BRANCH";
        const ctx = entry.contexts.find(c => c.scope_key === key && c.module_id === moduleId && c.branch_id === branchId);
        return ctx ? { granted: ctx.granted, denied: ctx.denied } : null;
      },
      onToggleRole: async (role, scopeKey, moduleId, branchId, checked) => {
        if (checked) {
          await apiSend(`/access/${ma.employeeId}/role-context`, "POST", { role_id: role.id, scope_key: scopeKey, module_id: moduleId, branch_id: branchId });
        } else {
          await apiSend(`/access/${ma.employeeId}/role-context/remove`, "POST", { role_id: role.id, scope_key: scopeKey, module_id: moduleId, branch_id: branchId });
        }
        showToast("Access updated.", "success");
        await refreshManageAccessTree();
      },
      onOpenOverride: (role, scopeKey, moduleId, branchId) => {
        openRoleOverrideModal({
          mode: "live", role, scopeKey, moduleId, branchId, employeeId: ma.employeeId,
          getCurrent: () => treeCtx.getContext(role.id, scopeKey, moduleId, branchId),
          onSave: async ({ assign, granted, denied }) => {
            if (assign && !treeCtx.getContext(role.id, scopeKey, moduleId, branchId)) {
              await apiSend(`/access/${ma.employeeId}/role-context`, "POST", { role_id: role.id, scope_key: scopeKey, module_id: moduleId, branch_id: branchId });
            }
            if (!assign) {
              await apiSend(`/access/${ma.employeeId}/role-context/remove`, "POST", { role_id: role.id, scope_key: scopeKey, module_id: moduleId, branch_id: branchId });
            } else {
              await apiSend(`/access/${ma.employeeId}/overrides`, "POST", { role_id: role.id, scope_key: scopeKey, module_id: moduleId, branch_id: branchId, granted, denied });
            }
            showToast("Permissions updated.", "success");
            await refreshManageAccessTree();
          },
        });
      },
    };
    renderAccessTree(els.manageAccessTree, treeCtx);
  }

  function onAddRoleAnotherModule() {
    const ma = state.manageAccess;
    openScopeModal({
      mode: "manage", employeeId: ma.employeeId, currentScope: { type: null },
      onApply: async (scope) => {
        // Just reveals the chosen module(s)/branch(es) in the tree by
        // re-rendering with them merged in — nothing is saved until a role
        // checkbox under the new module is actually checked.
        const extra = {};
        Object.entries(scope.modules || {}).forEach(([modId, cfg]) => { extra[modId] = cfg; });
        const data = await apiGet(`/access/${ma.employeeId}`);
        ma.tree = data.tree;
        const modulesPresent = {};
        data.tree.forEach(entry => entry.contexts.forEach(c => { if (c.module_id) { modulesPresent[c.module_id] = modulesPresent[c.module_id] || { branches: [] }; } }));
        const mergedScope = { type: "resource", modules: { ...modulesPresent, ...extra } };
        const treeCtxReRender = () => refreshManageAccessTreeWithScope(mergedScope);
        treeCtxReRender();
      },
    });
  }

  async function refreshManageAccessTreeWithScope(scope) {
    const ma = state.manageAccess;
    const data = await apiGet(`/access/${ma.employeeId}`);
    ma.tree = data.tree;
    const treeCtx = {
      scope,
      getContext: (roleId, scopeKey, moduleId, branchId) => {
        const entry = ma.tree.find(r => String(r.role_id) === String(roleId));
        if (!entry) return null;
        const ctx = entry.contexts.find(c => c.scope_key === scopeKey && c.module_id === moduleId && c.branch_id === branchId);
        return ctx ? { granted: ctx.granted, denied: ctx.denied } : null;
      },
      onToggleRole: async (role, scopeKey, moduleId, branchId, checked) => {
        if (checked) await apiSend(`/access/${ma.employeeId}/role-context`, "POST", { role_id: role.id, scope_key: scopeKey, module_id: moduleId, branch_id: branchId });
        else await apiSend(`/access/${ma.employeeId}/role-context/remove`, "POST", { role_id: role.id, scope_key: scopeKey, module_id: moduleId, branch_id: branchId });
        showToast("Access updated.", "success");
        await refreshManageAccessTree();
      },
      onOpenOverride: (role, scopeKey, moduleId, branchId) => {
        openRoleOverrideModal({
          mode: "live", role, scopeKey, moduleId, branchId, employeeId: ma.employeeId,
          getCurrent: () => treeCtx.getContext(role.id, scopeKey, moduleId, branchId),
          onSave: async ({ assign, granted, denied }) => {
            if (assign && !treeCtx.getContext(role.id, scopeKey, moduleId, branchId)) {
              await apiSend(`/access/${ma.employeeId}/role-context`, "POST", { role_id: role.id, scope_key: scopeKey, module_id: moduleId, branch_id: branchId });
            }
            if (!assign) await apiSend(`/access/${ma.employeeId}/role-context/remove`, "POST", { role_id: role.id, scope_key: scopeKey, module_id: moduleId, branch_id: branchId });
            else await apiSend(`/access/${ma.employeeId}/overrides`, "POST", { role_id: role.id, scope_key: scopeKey, module_id: moduleId, branch_id: branchId, granted, denied });
            showToast("Permissions updated.", "success");
            await refreshManageAccessTree();
          },
        });
      },
    };
    renderAccessTree(els.manageAccessTree, treeCtx);
  }

  // -----------------------------------------------------------------------
  // CUSTOM ROLE MODAL
  // -----------------------------------------------------------------------
  function openCustomRoleModal() {
    els.customRoleForm.reset();
    populateSelect($("uCustomRoleModule"), state.meta.modules.map(m => ({ value: m.id, label: m.name })), null, true);
    const perms = state.permissionsData;
    let html = `<div class="u-module-group-title">System permissions</div>` + permissionChecklistHtml(perms.system_permissions, () => false);
    Object.entries(perms.module_permissions_by_module).forEach(([modId, group]) => {
      html += `<div class="u-module-group-title">${escapeHtml(group.module_name)}</div>` + permissionChecklistHtml(group.permissions, () => false);
    });
    $("uCustomRolePermissions").innerHTML = html;
    syncPermissionDependencies($("uCustomRolePermissions"));
    bindPermissionDependencySync($("uCustomRolePermissions"));
    showOverlayAndModal(els.customRoleOverlay, els.customRoleModal);
  }
  function closeCustomRoleModal() {
    hideOverlayAndModal(els.customRoleOverlay, els.customRoleModal, null);
  }
  async function onCustomRoleFormSubmit(e) {
    e.preventDefault();
    const codes = [...$("uCustomRolePermissions").querySelectorAll("input:checked")].map(i => i.value);
    try {
      await apiSend("/roles", "POST", {
        name: $("uCustomRoleName").value.trim(), description: $("uCustomRoleDescription").value.trim() || null,
        module_id: $("uCustomRoleModule").value || null, permission_codes: codes,
      });
      showToast("Custom role created.", "success");
      state.rolesData = await apiGet("/roles");
      closeCustomRoleModal();
    } catch (err) { showToast(err.message || "Unable to create role.", "error"); }
  }

  // -----------------------------------------------------------------------
  // EVENT WIRING
  // -----------------------------------------------------------------------
  function wireEvents() {
    els.searchInput.addEventListener("input", onSearchInput);
    [els.filterStatus, els.filterPersonType, els.filterModule, els.filterAccessType].forEach(el => el.addEventListener("change", onFilterChange));
    els.sort.addEventListener("change", onSortChange);
    els.errorState.querySelector('[data-action="retry-load"]').addEventListener("click", loadUsers);

    els.userList.addEventListener("click", (e) => { const row = e.target.closest(".u-user-row"); if (row) openDrawer(row.dataset.userId); });
    els.userList.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && e.target.classList.contains("u-user-row")) { e.preventDefault(); openDrawer(e.target.dataset.userId); }
    });

    root.querySelector('[data-action="open-add-user"]').addEventListener("click", openAddUserWizard);
    els.wizardOverlay.addEventListener("click", closeWizard);
    root.querySelector('[data-action="close-wizard"]').addEventListener("click", closeWizard);
    els.wizardBackBtn.addEventListener("click", () => goStep(-1));
    els.wizardNextBtn.addEventListener("click", () => goStep(1));

    els.drawerOverlay.addEventListener("click", closeDrawer);
    root.querySelector('[data-action="close-drawer"]').addEventListener("click", closeDrawer);
    els.suspendBtn.addEventListener("click", onToggleSuspend);
    els.deactivateBtn.addEventListener("click", onToggleDeactivate);
    root.querySelector('[data-action="open-delete-confirm"]').addEventListener("click", onOpenDeleteConfirm);

    els.scopeOverlay.addEventListener("click", closeScopeModal);
    root.querySelector('[data-action="close-scope"]').addEventListener("click", closeScopeModal);
    els.scopeModal.addEventListener("click", onScopeChoiceClick);
    root.querySelector('[data-action="apply-scope"]').addEventListener("click", onApplyScope);

    els.roleOverrideOverlay.addEventListener("click", closeRoleOverrideModal);
    root.querySelector('[data-action="close-role-override"]').addEventListener("click", closeRoleOverrideModal);
    root.querySelector('[data-action="save-role-override"]').addEventListener("click", onSaveRoleOverride);

    els.manageAccessOverlay.addEventListener("click", closeManageAccess);
    root.querySelector('[data-action="close-manage-access"]').addEventListener("click", closeManageAccess);
    root.querySelector('[data-action="add-role-another-module"]').addEventListener("click", onAddRoleAnotherModule);

    els.customRoleOverlay.addEventListener("click", closeCustomRoleModal);
    root.querySelector('[data-action="close-custom-role"]').addEventListener("click", closeCustomRoleModal);
    els.customRoleForm.addEventListener("submit", onCustomRoleFormSubmit);

    els.confirmOverlay.addEventListener("click", closeConfirm);
    root.querySelector('[data-action="cancel-confirm"]').addEventListener("click", closeConfirm);
    els.confirmActionBtn.addEventListener("click", onConfirmAction);

    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      if (!els.confirmModal.hidden) closeConfirm();
      else if (!els.roleOverrideModal.hidden) closeRoleOverrideModal();
      else if (!els.scopeModal.hidden) closeScopeModal();
      else if (!els.manageAccessModal.hidden) closeManageAccess();
      else if (!els.customRoleModal.hidden) closeCustomRoleModal();
      else if (!els.wizardModal.hidden) closeWizard();
      else if (!els.drawer.hidden) closeDrawer();
    });
  }

  // -----------------------------------------------------------------------
  // BOOTSTRAP
  // -----------------------------------------------------------------------
  wireEvents();
  (async function bootstrap() {
    setListViewState("loading");
    try {
      await loadReferenceData();
      const createdEmployeeId = root.dataset.createdEmployeeId;
      if (createdEmployeeId || root.dataset.resumeWizard === "true") {
        let handoff = null;
        try {
          handoff = JSON.parse(window.sessionStorage.getItem("usersWizardHandoff") || "null");
        } catch (err) {
          console.error("Unable to restore the user setup flow after creating a linked person.", err);
          window.sessionStorage.removeItem("usersWizardHandoff");
          showToast("The person was created, but the prior setup step could not be restored.", "error");
        }
        if (handoff && ["employee", "supplier", "customer"].includes(handoff.person_type)) {
          state.wizard = handoff;
          state.wizard.step = "person";
          if (createdEmployeeId) {
            state.wizard.mode = "existing";
            state.wizard.existing_person_id = String(createdEmployeeId);
          }
          if (root.dataset.createdPersonType === handoff.person_type && root.dataset.createdPersonId) {
            state.wizard.mode = "existing";
            state.wizard.existing_person_id = String(root.dataset.createdPersonId);
            if (handoff.person_type === "customer" && root.dataset.createdCustomerType) {
              state.wizard.customer_type = root.dataset.createdCustomerType;
            }
          }
          window.sessionStorage.removeItem("usersWizardHandoff");
          await renderWizardStep();
          showOverlayAndModal(els.wizardOverlay, els.wizardModal);
        }
      }
      await loadUsers();
    }
    catch (err) { console.error(err); setListViewState("error"); }
  })();
}

// Dashboard loader wiring: call initializeUsers() after loadPage() injects
// this partial into #mainContent, e.g.:
//
//   function loadPage(url, clickedLink) {
//     fetch(url).then(r => r.text()).then(html => {
//       document.getElementById("mainContent").innerHTML = html;
//       if (url.includes("/users")) initializeUsers();
//     });
//   }
//
// No DOMContentLoaded listener here on purpose, and no window.location.href
// navigation anywhere above — everything stays inside this modal/drawer
// workflow per spec section 23.

function initializePeople() {
    'use strict';
    const root = document.getElementById('peoplePage');

    if (!root || root.dataset.initialized === 'true') {
        return;
    }

    root.dataset.initialized = 'true';

    const cards = root.querySelectorAll('[data-people-url]');
    //console.log("called")
    cards.forEach(function (card) {

        card.addEventListener('click', function () {

            const targetUrl = card.dataset.peopleUrl;

            if (!targetUrl) {
                return;
            }

            loadPage(targetUrl, card);

        });

    });
}

/*
 * UOMS — People / Users page client logic.
 *
 * Everything lives inside initializeUsers() so the dashboard's dynamic page
 * loader can call it after injecting users.html, safely and repeatedly
 * (spec sections 28/41/42). No DOMContentLoaded dependency, no polluted
 * globals other than initializeUsers itself.
 */

function initializeEmployees() {
  const root = document.getElementById("employeesPage");
  const constructionSite = root ? (root.dataset.constructionSite || "") : "";
  if (!root) return; // page not on screen — nothing to do

  // Guard against double-initialization when the loader calls us more than
  // once for the same DOM (e.g. re-navigating back to People).
  if (root.dataset.initialized === "true") {
    // Still safe to re-run a fresh data load in case data changed elsewhere.
    loadPeople();
    return;
  }
  root.dataset.initialized = "true";
  if (constructionSite) {
    [document.getElementById("upFilterModule"), document.getElementById("upFilterUnit")].forEach((select) => { if (select) select.disabled = true; });
    const returnButton = root.querySelector("[data-construction-return]");
    if (returnButton) returnButton.addEventListener("click", () => {
      sessionStorage.setItem("constructionReturnSection", "resources");
      if (typeof window.loadPage === "function") window.loadPage(`/construction/site/${encodeURIComponent(constructionSite)}`, null, "construction").then(() => setActiveSidebarPage("home"));
    }, { once: true });
  }

  // ---------------------------------------------------------------------
  // STATE
  // ---------------------------------------------------------------------
  const state = {
    people: [],
    modules: [],
    unitsByModule: {},     // module_id -> [{id,name}]
    rolesByModule: {},     // module_id -> [role, ...]
    meta: null,            // employment types, payment enums, etc.
    filters: {
      q: "",
      module_id: "",
      unit_id: "",
      role: "",
      employment_type: "",
      groupBy: constructionSite ? "none" : (root.dataset.managementScope === "multi_domain" ? "module" : "none")
    },
    selectedPersonId: null,
    formMode: "add",       // 'add' | 'edit'
    attendance: { personId: null, days: [], periodLabel: "" },
    payment: { personId: null, preview: null, employee: null, deductions: [], periodStart: null, periodEnd: null, ignoreRules: false, contractMode: false, contracts: [], contractAmounts: {}, editingContractActivityId: null, handoff: null, confirmedContractOverpaymentFingerprint: null, requestId: null, requestFingerprint: null },
    mode: null,
    cashGroupSelecting: false,
    cashGroupPersonIds: new Set(),
    searchDebounceTimer: null,
  };

  // ---------------------------------------------------------------------
  // DOM SHORTHAND
  // ---------------------------------------------------------------------
  const $ = (id) => document.getElementById(id);

  const els = {
    searchInput: $("upSearchInput"),
    filterModule: $("upFilterModule"),
    filterUnit: $("upFilterUnit"),
    filterRole: $("upFilterRole"),
    filterEmploymentType: $("upFilterEmploymentType"),
    filterGroupBy: $("upFilterGroupBy"),

    loadingState: $("upLoadingState"),
    errorState: $("upErrorState"),
    emptyState: $("upEmptyState"),
    peopleList: $("upPeopleList"),

    drawerOverlay: $("upDrawerOverlay"),
    drawer: $("upPersonDrawer"),
    drawerName: $("upDrawerName"),
    drawerSub: $("upDrawerSub"),
    drawerBody: $("upDrawerBody"),

    formOverlay: $("upFormOverlay"),
    formModal: $("upFormModal"),
    formTitle: $("upFormTitle"),
    personForm: $("upPersonForm"),
    formSubmitBtn: $("upFormSubmitBtn"),

    attendanceOverlay: $("upAttendanceOverlay"),
    attendanceModal: $("upAttendanceModal"),
    attendancePeriodLabel: $("upAttendancePeriodLabel"),
    attendanceGrid: $("upAttendanceGrid"),

    paymentOverlay: $("upPaymentOverlay"),
    paymentModal: $("upPaymentModal"),
    paymentEarlyFields: $("upEarlyPaymentFields"),
    contractPaymentFields: $("upContractPaymentFields"),
    contractActivityList: $("upContractActivityList"),
    contractCreditSummary: $("upContractCreditSummary"),
    contractPaymentCreditPreview: $("upContractPaymentCreditPreview"),
    applyContractCredit: $("upApplyContractCredit"),
    contractOverdraftAction: $("upContractOverdraftAction"),
    contractAmountOverlay: $("upContractAmountOverlay"),
    contractAmountModal: $("upContractAmountModal"),
    contractAmountTitle: $("upContractAmountTitle"),
    contractAmountDetails: $("upContractAmountDetails"),
    contractAmountInput: $("upContractAmountInput"),
    contractAmountPreview: $("upContractAmountPreview"),
    contractWarningOverlay: $("upContractWarningOverlay"),
    contractWarningModal: $("upContractWarningModal"),
    contractWarningBody: $("upContractWarningBody"),
    salaryPeriodFields: $("upSalaryPeriodFields"),
    paymentPeriodStart: $("upPaymentPeriodStart"),
    paymentPeriodEnd: $("upPaymentPeriodEnd"),
    salaryAmountNow: $("upSalaryAmountNow"),
    applyPayrollCredit: $("upApplyPayrollCredit"),
    payrollOverdraftAction: $("upPayrollOverdraftAction"),
    paymentType: $("upPaymentType"),
    paymentAmountNow: $("upPaymentAmountNow"),
    paymentDeductFromPeriod: $("upEarlyPaymentDeduct"),
    paymentNote: $("upEarlyPaymentNote"),
    paymentPeriodLabel: $("upPaymentPeriodLabel"),
    paymentSummary: $("upPaymentSummary"),
    deductionsList: $("upDeductionsList"),
    paymentTotals: $("upPaymentTotals"),
    paymentIgnoreRules: $("upPaymentIgnoreRules"),
    payrollSettingsOverlay: $("upPayrollSettingsOverlay"),
    payrollSettingsModal: $("upPayrollSettingsModal"),

    reviewOverlay: $("upReviewOverlay"),
    reviewModal: $("upReviewModal"),
    reviewBody: $("upReviewBody"),

    confirmOverlay: $("upConfirmOverlay"),
    confirmModal: $("upConfirmModal"),
    confirmTitle: $("upConfirmTitle"),
    confirmBody: $("upConfirmBody"),

    toast: $("upToast"),
    cashGroupButton: root.querySelector('[data-action="start-cash-group"]'),
    cashGroupToolbar: $("upCashGroupToolbar"),
    cashGroupCoordinator: $("upCashGroupCoordinator"),
    cashNoteValue: $("upCashNoteValue"),
    cashGroupIgnoreRules: $("upCashGroupIgnoreRules"),
    cashGroupNote: $("upCashGroupNote"),
    modeHint: $("upModeHint"),
  };

  // ---------------------------------------------------------------------
  // MODAL / DRAWER FOCUS MANAGEMENT
  // ---------------------------------------------------------------------
  //
  // Prevents:
  // "Blocked aria-hidden on an element because its descendant retained
  // focus."
  //
  // We remember the element that opened each modal. When the modal closes,
  // focus is returned to that element BEFORE aria-hidden="true" is applied.
  //
  const modalFocusReturn = new WeakMap();

  function syncMainContentBounds() {
    const container = document.getElementById("mainContent");
    if (!container) return;
    const rect = container.getBoundingClientRect();
    const top = Math.max(0, rect.top);
    const left = Math.max(0, rect.left);
    const right = Math.min(window.innerWidth, rect.right);
    const bottom = Math.min(window.innerHeight, rect.bottom);
    root.style.setProperty("--up-content-top", `${top}px`);
    root.style.setProperty("--up-content-left", `${left}px`);
    root.style.setProperty("--up-content-width", `${Math.max(0, right - left)}px`);
    root.style.setProperty("--up-content-height", `${Math.max(0, bottom - top)}px`);
  }

  function rememberModalTrigger(modal, trigger) {
    if (!modal || !trigger) return;
    modalFocusReturn.set(modal, trigger);
  }

  function getSafeFocusableElement(element) {
    if (!element) return null;
    if (!document.contains(element)) return null;
    if (element.hidden || element.disabled) return null;

    // Do not return an element that is itself inside a hidden modal/drawer.
    const hiddenAncestor = element.closest(
      '[aria-hidden="true"], [hidden]'
    );

    if (hiddenAncestor) return null;

    return element;
  }

  function restoreModalFocus(modal, fallback = null) {
    if (!modal) return;

    const trigger = getSafeFocusableElement(modalFocusReturn.get(modal));
    const fallbackElement = getSafeFocusableElement(fallback);

    if (modal.contains(document.activeElement)) {

        if (trigger) {
            trigger.focus({ preventScroll: true });
        } else if (fallbackElement) {
            fallbackElement.focus({ preventScroll: true });
        } else if (root && document.contains(root)) {
            const hadTabIndex = root.hasAttribute("tabindex");
            const oldTabIndex = root.getAttribute("tabindex");

            if (!hadTabIndex) {
                root.setAttribute("tabindex", "-1");
            }

            root.focus({ preventScroll: true });

            if (!hadTabIndex) {
                root.removeAttribute("tabindex");
            } else if (oldTabIndex !== null) {
                root.setAttribute("tabindex", oldTabIndex);
            }
        } else if (document.body) {
            document.body.setAttribute("tabindex", "-1");
            document.body.focus({ preventScroll: true });
        }

        console.log("Modal focus restoration:", {
            trigger,
            fallbackElement,
            activeElement: document.activeElement,
            stillInsideModal: modal.contains(document.activeElement)
        });
    }

    modalFocusReturn.delete(modal);
}

  // ---------------------------------------------------------------------
  // API HELPERS
  // ---------------------------------------------------------------------
  const API_BASE = "/employees/api";

  async function apiGet(path) {
    const res = await fetch(`${API_BASE}${path}`);
    const json = await res.json();
    if (!res.ok || json.status === "error") throw new Error(json.message || "Request failed.");
    return json.data;
  }

  async function apiSend(path, method, body) {
    const res = await fetch(`${API_BASE}${path}`, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    const json = await res.json();
    if (!res.ok || json.status === "error") throw new Error(json.message || "Request failed.");
    return json.data;
  }

  // ---------------------------------------------------------------------
  // TOAST
  // ---------------------------------------------------------------------
  let toastTimer = null;

  function showToast(message, kind) {
    els.toast.textContent = message;
    els.toast.className = "up-toast" + (kind ? ` up-toast-${kind}` : "");
    els.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      els.toast.hidden = true;
    }, 2600);
  }

  // ---------------------------------------------------------------------
  // FORMAT HELPERS
  // ---------------------------------------------------------------------
  function money(n) {
    if (n === null || n === undefined || n === "") return "—";
    const num = Number(n);
    return "KES " + num.toLocaleString("en-KE", { maximumFractionDigits: 0 });
  }

  function initials(name) {
    return (name || "?")
      .split(" ")
      .filter(Boolean)
      .slice(0, 2)
      .map(w => w[0].toUpperCase())
      .join("");
  }

  function statusBadgeClass(status) {
    if (status === "active") return "up-badge-active";
    if (status === "suspended") return "up-badge-suspended";
    return "up-badge-inactive";
  }

  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str == null ? "" : String(str);
    return div.innerHTML;
  }

  // ---------------------------------------------------------------------
  // INITIAL REFERENCE DATA
  // ---------------------------------------------------------------------
  async function loadReferenceData() {
    const [modules, meta] = await Promise.all([
      apiGet("/modules"),
      apiGet("/meta")
    ]);

    state.modules = modules;
    state.meta = meta;

    populateSelect(
      els.filterModule,
      modules.map(m => ({ value: m.id, label: m.name })),
      "All Modules"
    );

    populateSelect(
      els.filterRole,
      [],
      "All Job Functions"
    );

    populateSelect(
      els.filterEmploymentType,
      meta.employment_types.map(t => ({ value: t, label: t })),
      "All Employment Types"
    );

    // Preload units/roles for every module so switching filters feels instant.
    await Promise.all(modules.map(async (m) => {
      const [units, roles] = await Promise.all([
        apiGet(`/modules/${m.id}/units`),
        apiGet(`/modules/${m.id}/roles`)
      ]);

      state.unitsByModule[m.id] = units;
      state.rolesByModule[m.id] = roles;
    }));
  }

  function populateSelect(selectEl, options, allLabel) {
    const current = selectEl.value;

    selectEl.innerHTML = "";

    if (allLabel) {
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

    if ([...selectEl.options].some(o => o.value === current)) {
      selectEl.value = current;
    }
  }

  // Unit filter depends on the selected module.
  function refreshUnitFilterOptions() {
    const moduleId = els.filterModule.value;

    if (!moduleId) {
      els.filterUnit.innerHTML = "";

      const optAll = document.createElement("option");
      optAll.value = "";
      optAll.textContent = "All Units";
      els.filterUnit.appendChild(optAll);

      state.modules.forEach(m => {
        const units = state.unitsByModule[m.id] || [];

        if (!units.length) return;

        const group = document.createElement("optgroup");
        group.label = m.name;

        units.forEach(u => {
          const o = document.createElement("option");
          o.value = u.id;
          o.textContent = u.name;
          group.appendChild(o);
        });

        els.filterUnit.appendChild(group);
      });
    } else {
      const units = state.unitsByModule[moduleId] || [];

      populateSelect(
        els.filterUnit,
        units.map(u => ({ value: u.id, label: u.name })),
        "All Units"
      );
    }
  }

  // Role filter also depends on the selected module.
  function refreshRoleFilterOptions() {
    const moduleId = els.filterModule.value;

    let roles;

    if (!moduleId) {
      const set = new Set();

      state.modules.forEach(m =>
        (state.rolesByModule[m.id] || []).forEach(r => set.add(r))
      );

      roles = [...set].sort();
    } else {
      roles = state.rolesByModule[moduleId] || [];
    }

    populateSelect(
      els.filterRole,
      roles.map(r => ({ value: r, label: r })),
      "All Job Functions"
    );
  }

  // ---------------------------------------------------------------------
  // LOAD PEOPLE
  // ---------------------------------------------------------------------
  function setViewState(view) {
    els.loadingState.hidden = view !== "loading";
    els.errorState.hidden = view !== "error";
    els.emptyState.hidden = view !== "empty";
    els.peopleList.hidden = view !== "ready";
  }

  async function loadPeople() {
    setViewState("loading");

    try {
      const params = new URLSearchParams();

      if (state.filters.q) params.set("q", state.filters.q);
      if (state.filters.module_id) params.set("module_id", state.filters.module_id);
      if (state.filters.unit_id) params.set("unit_id", state.filters.unit_id);
      if (state.filters.role) params.set("role", state.filters.role);
      if (state.filters.employment_type) {
        params.set("employment_type", state.filters.employment_type);
      }

      params.set("status", "active");
      if (constructionSite) params.set("construction_site", constructionSite);

      const people = await apiGet(`/people?${params.toString()}`);

      state.people = people;

      if (!people.length) {
        setViewState("empty");
      } else {
        setViewState("ready");
        renderPeopleList();
      }
    } catch (err) {
      console.error(err);
      setViewState("error");
    }
  }

  // ---------------------------------------------------------------------
  // GROUPING + RENDER
  // ---------------------------------------------------------------------
  function groupPeople(people, groupBy) {
    if (groupBy === "none") {
      return [{ key: "all", label: "All people", items: people }];
    }

    const groups = new Map();

    people.forEach(p => {
      let key;
      let label;

      if (groupBy === "module") {
        key = p.module_id;
        label = p.module_name || "Unassigned";
      } else if (groupBy === "unit") {
        key = p.unit_id || "none";
        label = p.unit_name || "No unit";
      } else if (groupBy === "role") {
        key = p.role;
        label = p.role;
      } else if (groupBy === "employment_type") {
        key = p.employment_type;
        label = p.employment_type;
      } else {
        key = "all";
        label = "All people";
      }

      if (!groups.has(key)) {
        groups.set(key, {
          key,
          label,
          items: []
        });
      }

      groups.get(key).items.push(p);
    });

    return [...groups.values()].sort((a, b) =>
      a.label.localeCompare(b.label)
    );
  }

  function personRowHtml(p) {
    const isCompleted = state.mode === "attendance"
      ? p.attendance_done
      : state.mode === "payment" && p.payment_done;
    const isGroupSelected = state.cashGroupPersonIds.has(Number(p.id));
    return `
      <div
           data-person-id="${p.id}"
           tabindex="0"
           role="button"
           aria-pressed="${isGroupSelected}"
           class="${"up-person-row" + (isCompleted ? " up-person-completed" : "") + (isGroupSelected ? " up-person-selected" : "")}">

        ${state.cashGroupSelecting ? `<span class="up-row-selection" aria-hidden="true">${isGroupSelected ? "✓ Selected" : "Select"}</span>` : ""}
        <div class="up-avatar">${initials(p.name)}</div>

        <div class="up-person-main">
          <div class="up-person-name">
            ${escapeHtml(p.name)}
            ${p.status !== "active"
              ? `<span class="up-badge ${statusBadgeClass(p.status)}">${p.status}</span>`
              : ""}
          </div>

          <div class="up-person-meta">
            ${escapeHtml(p.role)}
            ${root.dataset.managementScope === "multi_domain" ? " · " + escapeHtml(p.module_name || "") : ""}
            ${p.unit_name ? " · " + escapeHtml(p.unit_name) : ""}
          </div>
        </div>

        <div class="up-person-contact">
          <div>${escapeHtml(p.phone || "")}</div>
          <div>${escapeHtml(p.email || "")}</div>
        </div>

        <div class="up-person-tags">
          <span class="up-badge up-badge-neutral">
            ${escapeHtml(p.employment_type)}
          </span>
        </div>

      </div>
    `;
  }

  function renderPeopleList() {
    const groups = groupPeople(
      state.people,
      state.filters.groupBy
    );

    els.peopleList.innerHTML = groups.map(g => `
      <div class="up-group">

        <div class="up-group-header">
          <span class="up-group-title">
            ${escapeHtml(g.label)}
          </span>

          <span class="up-group-count">
            ${g.items.length}
            ${g.items.length === 1 ? "person" : "people"}
          </span>
        </div>

        ${g.items.map(personRowHtml).join("")}

      </div>
    `).join("");
  }

  // ---------------------------------------------------------------------
  // SEARCH
  // ---------------------------------------------------------------------
  function onSearchInput() {
    clearTimeout(state.searchDebounceTimer);

    state.searchDebounceTimer = setTimeout(() => {
      state.filters.q = els.searchInput.value.trim();
      loadPeople();
    }, 350);
  }

  // ---------------------------------------------------------------------
  // FILTER CHANGE HANDLERS
  // ---------------------------------------------------------------------
  function onModuleFilterChange() {
    state.filters.module_id = els.filterModule.value;
    state.filters.unit_id = "";
    state.filters.role = "";

    refreshUnitFilterOptions();
    refreshRoleFilterOptions();
    loadPeople();
  }

  function onUnitFilterChange() {
    state.filters.unit_id = els.filterUnit.value;
    loadPeople();
  }

  function onRoleFilterChange() {
    state.filters.role = els.filterRole.value;
    loadPeople();
  }

  function onEmploymentTypeFilterChange() {
    state.filters.employment_type = els.filterEmploymentType.value;
    loadPeople();
  }

  function onGroupByChange() {
    state.filters.groupBy = els.filterGroupBy.value;
    renderPeopleList();
  }

  function setEmployeeMode(mode) {
    state.mode = state.mode === mode ? null : mode;
    state.cashGroupSelecting = false;
    state.cashGroupPersonIds.clear();
    els.cashGroupToolbar.hidden = true;
    els.cashGroupButton.hidden = state.mode !== "payment";
    els.cashGroupButton.setAttribute("aria-pressed", "false");
    els.cashGroupButton.textContent = "Pay a cash group";
    root.querySelector('[data-action="open-attendance-mode"]')
      .setAttribute("aria-pressed", String(state.mode === "attendance"));
    root.querySelector('[data-action="open-payment-mode"]')
      .setAttribute("aria-pressed", String(state.mode === "payment"));
    els.modeHint.hidden = !state.mode;
    els.modeHint.textContent = state.mode === "attendance"
      ? "Attendance mode is active. Select an employee to record attendance; select Attendance mode again to exit."
      : state.mode === "payment"
        ? "Payment mode is active. Select an employee to prepare payment, or start a cash group payout."
        : "";
    renderPeopleList();
  }

  function markPersonHandled(personId, kind) {
    const person = state.people.find(item => Number(item.id) === Number(personId));
    if (person) person[`${kind}_done`] = true;
    renderPeopleList();
  }

  function updateAttendanceCompletion() {
    const person = state.people.find(item => Number(item.id) === Number(state.attendance.personId));
    if (person) {
      person.attendance_done = state.attendance.days.some(day => day.is_today && day.recorded);
    }
    renderPeopleList();
  }

  function startCashGroupSelection() {
    if (state.cashGroupSelecting) {
      cancelCashGroupSelection();
      return;
    }
    state.cashGroupSelecting = true;
    state.cashGroupPersonIds.clear();
    els.cashGroupToolbar.hidden = false;
    els.cashGroupButton.setAttribute("aria-pressed", "true");
    els.cashGroupButton.textContent = "Cancel cash group";
    els.cashGroupCoordinator.innerHTML = '<option value="">No coordinator</option>' +
      state.people.map(person =>
        `<option value="${person.id}">${escapeHtml(person.name)}</option>`
      ).join("");
    renderPeopleList();
    els.cashGroupToolbar.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function cancelCashGroupSelection() {
    state.cashGroupSelecting = false;
    state.cashGroupPersonIds.clear();
    els.cashGroupToolbar.hidden = true;
    els.cashGroupButton.setAttribute("aria-pressed", "false");
    els.cashGroupButton.textContent = "Pay a cash group";
    renderPeopleList();
  }

  async function submitCashGroup() {
    const employeeIds = [...state.cashGroupPersonIds];
    if (!employeeIds.length) {
      showToast("Select at least one employee for the cash group.", "error");
      return;
    }
    try {
      const previews = await Promise.all(employeeIds.map(id =>
        apiGet(`/people/${id}/payment-preview?ignore_rules=${els.cashGroupIgnoreRules.checked}`)
      ));
      const estimatedTotal = previews.reduce(
        (total, preview) => total + Math.max(0, preview.gross_amount + preview.attendance_adjustment),
        0
      );
      const coordinator = state.people.find(person =>
        Number(person.id) === Number(els.cashGroupCoordinator.value)
      );
      const noteValue = Number(els.cashNoteValue.value) || 0;
      const noteMessage = noteValue
        ? ` This is ${Math.floor(estimatedTotal / noteValue)} full KES ${noteValue} notes plus a KES ${(estimatedTotal % noteValue).toLocaleString("en-KE")} remainder.`
        : "";
      if (!window.confirm(
        `Record cash payouts totaling ${money(estimatedTotal)} for ${employeeIds.length} employees${coordinator ? `, coordinated by ${coordinator.name}` : ""}? Each employee's entitlement will be recorded separately.${noteMessage}`
      )) return;
      const firstPreview = previews[0];
      const result = await apiSend("/payment-groups", "POST", {
        employee_ids: employeeIds,
        period_start: firstPreview.period_start,
        period_end: firstPreview.period_end,
        coordinator_employee_id: els.cashGroupCoordinator.value || null,
        cash_note_value: els.cashNoteValue.value || 0,
        ignore_rules: els.cashGroupIgnoreRules.checked,
        notes: els.cashGroupNote.value.trim(),
      });
      showToast(
        `Cash group recorded: ${money(result.total_amount)} for ${result.employee_payments.length} employees.`,
        "success"
      );
      cancelCashGroupSelection();
      await loadPeople();
    } catch (err) {
      showToast(err.message || "Unable to record cash group payment.", "error");
    }
  }

  function handlePersonRow(personId) {
    if (state.cashGroupSelecting && state.mode === "payment") {
      const id = Number(personId);
      if (state.cashGroupPersonIds.has(id)) {
        state.cashGroupPersonIds.delete(id);
      } else {
        state.cashGroupPersonIds.add(id);
      }
      renderPeopleList();
      return;
    }
    if (state.mode === "attendance") {
      openAttendanceModal(personId);
    } else if (state.mode === "payment") {
      openPaymentModal(personId);
    } else {
      openDrawer(personId);
    }
  }

  // ---------------------------------------------------------------------
  // PERSON DETAILS DRAWER
  // ---------------------------------------------------------------------
  async function openDrawer(personId) {
    syncMainContentBounds();
    const trigger = document.querySelector(
      `.up-person-row[data-person-id="${CSS.escape(String(personId))}"]`
    );

    rememberModalTrigger(els.drawer, trigger);

    state.selectedPersonId = personId;

    els.drawerOverlay.hidden = false;
    els.drawer.hidden = false;
    els.drawer.setAttribute("aria-hidden", "false");

    els.drawerBody.innerHTML = `
      <div class="up-skeleton"
           style="width:60%;height:14px;margin-bottom:10px;"></div>

      <div class="up-skeleton"
           style="width:90%;height:14px;margin-bottom:10px;"></div>

      <div class="up-skeleton"
           style="width:75%;height:14px;"></div>
    `;

    try {
      const [person, attendance, payments] = await Promise.all([
        apiGet(`/people/${personId}`),
        apiGet(`/people/${personId}/attendance`),
        apiGet(`/people/${personId}/payments`)
      ]);

      renderDrawer(person, attendance, payments);
    } catch (err) {
      els.drawerBody.innerHTML = `
        <p class="up-muted">
          Unable to load this person's details.
        </p>
      `;

      console.error(err);
    }
  }

  function closeDrawer() {
    // IMPORTANT:
    // Focus must leave the drawer before aria-hidden="true".
    restoreModalFocus(els.drawer);

    els.drawerOverlay.hidden = true;
    els.drawer.hidden = true;
    els.drawer.setAttribute("aria-hidden", "true");

    state.selectedPersonId = null;

    document.getElementById("upMoreMenuInline")?.remove();
  }

  function dlRow(label, value) {
    return `
      <div class="up-dl-row">
        <div class="up-dl-label">
          ${escapeHtml(label)}
        </div>

        <div class="up-dl-value">
          ${value === null || value === undefined || value === ""
            ? "—"
            : escapeHtml(value)}
        </div>
      </div>
    `;
  }

  function renderDrawer(p, attendance, payments) {
    els.drawerName.textContent = p.name;

    els.drawerSub.textContent =
      `${p.role}${root.dataset.managementScope === "multi_domain" && p.module_name ? " · " + p.module_name : ""}${p.unit_name ? " · " + p.unit_name : ""}`;

    const attSummary = attendance.days.reduce((acc, d) => {
      acc[d.status] = (acc[d.status] || 0) + 1;
      return acc;
    }, {});

    const hasCompensation =
      p.payment_frequency && p.payment_frequency !== "";

    els.drawerBody.innerHTML = `
      <div class="up-section">
        <h3 class="up-section-title">
          Personal information
        </h3>

        <div class="up-dl">
          ${dlRow("Full name", p.name)}
          ${dlRow("Phone", p.phone)}
          ${dlRow("Email", p.email)}
          ${dlRow("Identifier", p.identifier)}
        </div>
      </div>

      <div class="up-section">
        <h3 class="up-section-title">
          Organization placement
        </h3>

        <div class="up-dl">
          ${dlRow("Organization job title", p.organization_role)}
          ${root.dataset.managementScope === "multi_domain" ? dlRow("Module", p.module_name) : ""}
          ${dlRow("Job function", p.role)}
          ${dlRow("Operating unit", p.unit_name)}
          ${dlRow("Reports to", p.reports_to_name)}
        </div>
      </div>

      <div class="up-section">
        <h3 class="up-section-title">
          Employment
        </h3>

        <div class="up-dl">
          ${dlRow("Employment type", p.employment_type)}
          ${dlRow("Start date", p.start_date)}
          ${dlRow("End date", p.end_date)}
          ${dlRow("Status", p.status)}
        </div>
      </div>

      ${hasCompensation ? `
        <div class="up-section">
          <h3 class="up-section-title">
            Compensation
          </h3>

          <div class="up-dl">
            ${dlRow("Payment basis", p.payment_basis)}
            ${dlRow("Amount", p.effective_payment_amount ? `${money(p.effective_payment_amount)}${p.uses_organization_payment_amount ? " · organization default" : ""}` : "—")}
            ${dlRow("Payment frequency", p.payment_frequency)}
            ${p.payroll_credit_balance ? dlRow("Payroll credit balance", money(p.payroll_credit_balance)) : ""}
            ${p.contract_credit_balance ? dlRow("Contract credit balance", money(p.contract_credit_balance)) : ""}
            ${dlRow("Payment method", p.payment_method)}
            ${dlRow("Scheduled payment day", p.payment_day)}
            ${dlRow("Payment account", p.payment_account)}
            ${dlRow("Payment notes", p.payment_notes)}
          </div>
        </div>
      ` : ""}

      <div class="up-section">
        <h3 class="up-section-title">
          Attendance — ${escapeHtml(attendance.period_label)}
        </h3>

        <div class="up-attendance-summary">
          <div class="up-attendance-pill">
            <span class="num">${attSummary.present || 0}</span>
            <span class="lbl">Present</span>
          </div>

          <div class="up-attendance-pill">
            <span class="num">${attSummary.absent || 0}</span>
            <span class="lbl">Absent</span>
          </div>

          <div class="up-attendance-pill">
            <span class="num">${attSummary.leave || 0}</span>
            <span class="lbl">Leave</span>
          </div>

          <div class="up-attendance-pill">
            <span class="num">${attSummary.late || 0}</span>
            <span class="lbl">Late</span>
          </div>

          <div class="up-attendance-pill">
            <span class="num">${attSummary.unmarked || 0}</span>
            <span class="lbl">Unmarked</span>
          </div>
        </div>
      </div>

      <div class="up-section">
        <h3 class="up-section-title">
          Payment history
        </h3>

        ${payments.length
          ? payments.map(pay => `
            <div class="up-payment-history-item">
              <div class="row1">
                <span>${escapeHtml(pay.payment_type || "salary")} · ${escapeHtml(pay.period_label)}</span>
                <span>${money(pay.net_amount)}</span>
              </div>

              <div class="row2">
                <span>Paid ${escapeHtml(pay.paid_on)}</span>
                <span>${pay.period_deduction_amount ? `Period deduction ${money(pay.period_deduction_amount)}` : escapeHtml(pay.status)}</span>
              </div>
              ${pay.payroll_credit_applied ? `<div class="row2"><span>Payroll credit applied</span><span>${money(pay.payroll_credit_applied)}</span></div>` : ""}
              ${pay.overdraft_amount ? `<div class="row2"><span>Overpayment ${escapeHtml(pay.overdraft_action || "")}</span><span>${money(pay.overdraft_amount)}</span></div>` : ""}
              ${(pay.contract_allocations || []).map(allocation => `
                <div class="row2"><span>${escapeHtml(allocation.activity_title || allocation.activity_id)}</span><span>${money(allocation.cash_amount)}${allocation.credit_used ? ` + ${money(allocation.credit_used)} credit` : ""}</span></div>
              `).join("")}
              ${pay.note ? `<div class="row2">${escapeHtml(pay.note)}</div>` : ""}
            </div>
          `).join("")
          : `<p class="up-muted">No payments recorded yet.</p>`
        }
      </div>
    `;
  }

  // ---------------------------------------------------------------------
  // MORE MENU
  // ---------------------------------------------------------------------
  function toggleMoreMenu() {
    const menu = document.querySelector(".up-more-menu");
    const btn = document.querySelector('[data-action="toggle-more"]');

    if (!menu || !btn) return;

    const isHidden = menu.hidden;

    menu.hidden = !isHidden;
    btn.setAttribute("aria-expanded", String(isHidden));
  }

  // ---------------------------------------------------------------------
  // ADD / EDIT PERSON MODAL
  // ---------------------------------------------------------------------
  const formEls = {
    id: $("upFormPersonId"),
    name: $("upFieldName"),
    phone: $("upFieldPhone"),
    email: $("upFieldEmail"),
    orgRole: $("upFieldOrgRole"),
    module: $("upFieldModule"),
    role: $("upFieldRole"),
    customRoleWrap: $("upCustomRoleWrap"),
    customRole: $("upFieldCustomRole"),
    unit: $("upFieldUnit"),
    reportsTo: $("upFieldReportsTo"),
    startDate: $("upFieldStartDate"),
    endDate: $("upFieldEndDate"),
    employmentType: $("upFieldEmploymentType"),
    compensationFieldset: $("upCompensationFieldset"),
    paymentBasis: $("upFieldPaymentBasis"),
    paymentFrequency: $("upFieldPaymentFrequency"),
    paymentAmount: $("upFieldPaymentAmount"),
    amountLabel: $("upAmountLabel"),
    contractAmountHint: $("upContractAmountHint"),
    paymentMethod: $("upFieldPaymentMethod"),
    paymentDayWrap: $("upPaymentDayWrap"),
    paymentDay: $("upFieldPaymentDay"),
    paymentAccount: $("upFieldPaymentAccount"),
    paymentNotes: $("upFieldPaymentNotes"),
  };

  const NO_DEFAULT_PAY_TYPES = new Set(["Volunteer"]);

  function populateStaticFormSelects() {
    populateSelect(
      formEls.orgRole,
      state.meta.organization_roles.map(r => ({
        value: r,
        label: r
      })),
      null
    );

    populateSelect(
      formEls.module,
      state.modules.map(m => ({
        value: m.id,
        label: m.name
      })),
      null
    );

    populateSelect(
      formEls.employmentType,
      state.meta.employment_types.map(t => ({
        value: t,
        label: t
      })),
      null
    );

    populateSelect(
      formEls.paymentBasis,
      state.meta.payment_bases.map(t => ({
        value: t,
        label: t
      })),
      null
    );

    populateSelect(
      formEls.paymentFrequency,
      state.meta.payment_frequencies.map(t => ({
        value: t,
        label: t
      })),
      null
    );

    populateSelect(
      formEls.paymentMethod,
      state.meta.payment_methods.map(t => ({
        value: t,
        label: t
      })),
      null
    );

    populateSelect(
      formEls.reportsTo,
      state.people.map(p => ({
        value: p.id,
        label: p.name
      })),
      "— None —"
    );
  }

  function refreshFormRoleAndUnitOptions(preserveRole, preserveUnit) {
    const moduleId = formEls.module.value;

    const roles = state.rolesByModule[moduleId] || [];
    const units = state.unitsByModule[moduleId] || [];

    populateSelect(
      formEls.role,
      roles.map(r => ({
        value: r,
        label: r
      })),
      null
    );

    populateSelect(
      formEls.unit,
      units.map(u => ({
        value: u.id,
        label: u.name
      })),
      "— None —"
    );

    if (preserveRole && roles.includes(preserveRole)) {
      formEls.role.value = preserveRole;
    }

    if (preserveUnit) {
      formEls.unit.value = preserveUnit;
    }

    onRoleSelectChange();
  }

  function onModuleSelectChange() {
    refreshFormRoleAndUnitOptions();
  }

  function onRoleSelectChange() {
    formEls.customRoleWrap.hidden =
      formEls.role.value !== "Other / Custom Role";
  }

  function onEmploymentTypeSelectChange() {
    const type = formEls.employmentType.value;

    formEls.compensationFieldset.hidden =
      NO_DEFAULT_PAY_TYPES.has(type);

    if (type === "Casual" || type === "Temporary") {
      formEls.amountLabel.textContent = "Rate per day";
    } else if (type === "Contract") {
      formEls.amountLabel.textContent = "Default contract amount (optional)";
    } else if (type === "Consultant") {
      formEls.amountLabel.textContent = "Amount";
    } else {
      formEls.amountLabel.textContent = "Amount";
    }
    formEls.contractAmountHint.hidden = type !== "Contract";

    onPaymentFrequencyChange();
  }

  function onPaymentFrequencyChange() {
    const freq = formEls.paymentFrequency.value;

    formEls.paymentDayWrap.hidden =
      !["Monthly", "Bi-weekly", "Weekly"].includes(freq);
  }

  function openAddPersonForm() {
    state.formMode = "add";

    els.formTitle.textContent = "Add person";
    els.formSubmitBtn.textContent = "Save person";

    // Remember whichever element opened the form.
    rememberModalTrigger(
      els.formModal,
      document.activeElement
    );

    els.personForm.reset();

    formEls.id.value = "";

    populateStaticFormSelects();

    const requestedModuleName = (root.dataset.initialModule || "").trim().toLowerCase();
    const requestedModule = state.modules.find(module =>
      (module.name || "").trim().toLowerCase() === requestedModuleName
    );
    formEls.module.value = requestedModule?.id || state.modules[0]?.id || "";

    refreshFormRoleAndUnitOptions();
    const constructionAssignment = window.__constructionEmployeeAssignment;
    if (constructionAssignment?.unitId && formEls.module.value === String(requestedModule?.id || "")) {
      formEls.unit.value = String(constructionAssignment.unitId);
    }

    onEmploymentTypeSelectChange();

    showFormModal();
  }

  async function openEditPersonForm(personId) {
    state.formMode = "edit";

    els.formTitle.textContent = "Edit person";
    els.formSubmitBtn.textContent = "Save changes";

    rememberModalTrigger(
      els.formModal,
      document.activeElement
    );

    try {
      const p = await apiGet(`/people/${personId}`);

      populateStaticFormSelects();

      formEls.id.value = p.id;
      formEls.name.value = p.name || "";
      formEls.phone.value = p.phone || "";
      formEls.email.value = p.email || "";
      formEls.orgRole.value = p.organization_role || "";
      formEls.module.value = p.module_id || state.modules[0]?.id || "";

      refreshFormRoleAndUnitOptions(
        p.role,
        p.unit_id
      );

      if (p.reports_to) {
        formEls.reportsTo.value = p.reports_to;
      }

      formEls.employmentType.value =
        p.employment_type || "";

      formEls.paymentBasis.value =
        p.payment_basis || "";

      formEls.paymentFrequency.value =
        p.payment_frequency || "";

      formEls.paymentAmount.value =
        p.payment_amount || "";

      formEls.paymentMethod.value =
        p.payment_method || "";

      formEls.paymentDay.value =
        p.payment_day || "";
      formEls.startDate.value = p.start_date || "";
      formEls.endDate.value = p.end_date || "";
      formEls.paymentAccount.value = p.payment_account || "";
      formEls.paymentNotes.value = p.payment_notes || "";

      onEmploymentTypeSelectChange();

      showFormModal();
    } catch (err) {
      showToast(
        "Unable to load person for editing.",
        "error"
      );
    }
  }

  function showFormModal() {
    syncMainContentBounds();
    els.formOverlay.hidden = false;
    els.formModal.hidden = false;
    els.formModal.setAttribute(
      "aria-hidden",
      "false"
    );
  }

  function closeFormModal() {
    restoreModalFocus(els.formModal);

    els.formOverlay.hidden = true;
    els.formModal.hidden = true;
    els.formModal.setAttribute(
      "aria-hidden",
      "true"
    );
  }

  function getConstructionAssignmentContext() {
    let context = window.__constructionEmployeeAssignment;
    if (!context) {
      try {
        context = JSON.parse(window.sessionStorage.getItem("constructionEmployeeAssignment") || "null");
      } catch (error) {
        console.error("Unable to read construction employee assignment.", error);
        window.sessionStorage.removeItem("constructionEmployeeAssignment");
      }
    }
    return context;
  }

  async function cancelPersonForm() {
    const context = getConstructionAssignmentContext();
    closeFormModal();
    if (root.dataset.userHandoff === "true") {
      if (typeof window.loadPage !== "function") {
        showToast("Unable to return to the user setup flow.", "error");
        return;
      }
      await window.loadPage("/users/?resume_wizard=1", null, "users");
      return;
    }
    if (root.dataset.constructionAdd !== "true" || !context?.siteId) return;

    try {
      await returnToConstructionAssignment(null, context);
    } catch (error) {
      showToast(error.message || "Unable to return to the construction assignment.", "error");
      showFormModal();
    }
  }

  async function returnToConstructionAssignment(person, context) {
    const mainContent = document.getElementById("mainContent");
    if (!mainContent || !context?.siteId) {
      throw new Error("Unable to return to the construction assignment.");
    }
    if (person) {
      context.employeeId = person.id;
      context.employeeUnitId = person.unit_id || "";
    } else {
      delete context.employeeId;
      delete context.employeeUnitId;
    }
    window.__constructionEmployeeAssignment = context;
    try { window.sessionStorage.setItem("constructionEmployeeAssignment", JSON.stringify(context)); } catch (error) { }
    mainContent.classList.add("loading");
    try {
      const response = await fetch(`/construction/site/${encodeURIComponent(context.siteId)}`, {
        headers: { "X-Requested-With": "XMLHttpRequest" }
      });
      if (!response.ok) throw new Error("The construction site could not be reopened.");
      clearBillingCountdowns(mainContent);
      mainContent.innerHTML = await response.text();
      const constructionRoot = mainContent.querySelector('[data-module="construction"]');
      if (constructionRoot && typeof window.initializeConstruction === "function") {
        window.initializeConstruction(constructionRoot);
      }
      setActiveSidebarPage(context.returnPage || "home");
      return true;
    } finally {
      mainContent.classList.remove("loading");
    }
  }

  async function onPersonFormSubmit(e) {
    e.preventDefault();

    const isCustomRole =
      formEls.role.value === "Other / Custom Role";

    const roleValue =
      isCustomRole
        ? (formEls.customRole.value.trim() || "Other / Custom Role")
        : formEls.role.value;

    const payload = {
      name: formEls.name.value.trim(),
      phone: formEls.phone.value.trim(),
      email: formEls.email.value.trim() || null,
      organization_role: formEls.orgRole.value,
      module_id: formEls.module.value,
      role: roleValue,
      custom_role_used: isCustomRole,
      unit_id: formEls.unit.value || null,
      reports_to: formEls.reportsTo.value || null,
      employment_type: formEls.employmentType.value,
      payment_basis: formEls.paymentBasis.value || null,
      payment_amount: formEls.paymentAmount.value
        ? Number(formEls.paymentAmount.value)
        : 0,
      payment_frequency:
        formEls.paymentFrequency.value || null,
      payment_method:
        formEls.paymentMethod.value || null,
      payment_day:
        formEls.paymentDay.value
          ? Number(formEls.paymentDay.value)
          : null,
      start_date: formEls.startDate.value || null,
      end_date: formEls.endDate.value || null,
      payment_account: formEls.paymentAccount.value.trim() || null,
      payment_notes: formEls.paymentNotes.value.trim() || null,
    };

    els.formSubmitBtn.disabled = true;

    const originalLabel =
      els.formSubmitBtn.textContent;

    els.formSubmitBtn.textContent =
      "Saving…";

    try {
      if (state.formMode === "add") {
        let constructionAssignment = window.__constructionEmployeeAssignment;
        if (!constructionAssignment) {
          try { constructionAssignment = JSON.parse(window.sessionStorage.getItem("constructionEmployeeAssignment") || "null"); }
          catch (error) { constructionAssignment = null; }
        }
        if (root.dataset.constructionAdd === "true" && constructionAssignment?.siteId) {
          const selectedModule = state.modules.find(module => String(module.id) === String(payload.module_id));
          if ((selectedModule?.name || "").trim().toLowerCase() !== "construction") {
            throw new Error("Choose Construction as the employee module so this person can be assigned to the activity.");
          }
        }
        const createdPerson = await apiSend(
          "/people",
          "POST",
          payload
        );

        if (root.dataset.userHandoff === "true") {
          closeFormModal();
          const usersUrl = `/users/?created_employee_id=${encodeURIComponent(createdPerson.id)}`;
          if (typeof window.loadPage !== "function") {
            throw new Error("Unable to return to the user setup flow.");
          }
          await window.loadPage(usersUrl, null, "users");
          return;
        }

        if (root.dataset.constructionAdd === "true" && constructionAssignment?.siteId) {
          constructionAssignment.employeeUnitId = createdPerson.unit_id || "";
          closeFormModal();
          await returnToConstructionAssignment(createdPerson, constructionAssignment);
          return;
        }

        showToast(
          "Person added.",
          "success"
        );
      } else {
        await apiSend(
          `/people/${formEls.id.value}`,
          "PUT",
          payload
        );

        showToast(
          "Person updated.",
          "success"
        );
      }

      closeFormModal();

      await loadPeople();

      if (
        state.formMode === "edit" &&
        state.selectedPersonId
      ) {
        openDrawer(
          state.selectedPersonId
        );
      }
    } catch (err) {
      showToast(
        err.message || "Unable to save person.",
        "error"
      );
    } finally {
      els.formSubmitBtn.disabled = false;
      els.formSubmitBtn.textContent =
        originalLabel;
    }
  }

  // ---------------------------------------------------------------------
  // ATTENDANCE MODAL
  // ---------------------------------------------------------------------
  const ATT_CYCLE = [
    "present",
    "absent",
    "leave",
    "late",
    "unmarked"
  ];

  const ATT_LABEL = {
    present: "Present",
    absent: "Absent",
    leave: "Leave",
    late: "Late",
    unmarked: "—"
  };

  const attendanceHint = root.querySelector(".up-attendance-modal-hint");

  async function openAttendanceModal(personId) {
    syncMainContentBounds();
    rememberModalTrigger(
      els.attendanceModal,
      document.activeElement
    );

    try {
      const data =
        await apiGet(
          `/people/${personId}/attendance`
        );

      state.attendance = {
        personId,
        days: data.days,
        periodLabel: data.period_label,
        isHourly: data.is_hourly
      };
      attendanceHint.textContent = data.is_hourly
        ? "Enter hours worked for each day; hourly pay is calculated from these entries."
        : "Click a day to cycle through Present → Absent → Leave → Late → Unmarked.";

      els.attendancePeriodLabel.textContent =
        data.period_label;

      renderAttendanceGrid();

      els.attendanceOverlay.hidden = false;
      els.attendanceModal.hidden = false;

      els.attendanceModal.setAttribute(
        "aria-hidden",
        "false"
      );
    } catch (err) {
      showToast(
        "Unable to load attendance.",
        "error"
      );
    }
  }

  function renderAttendanceGrid() {
    els.attendanceGrid.innerHTML =
      state.attendance.days.map((d, idx) => `
        <div
          class="up-att-cell up-att-${d.status}${d.eligible ? "" : " up-att-disabled"}${d.is_today ? " up-att-today" : ""}"
          data-index="${idx}"
          role="button"
          tabindex="${d.eligible ? "0" : "-1"}"
          aria-disabled="${!d.eligible}"
          aria-label="${d.date}${d.is_today ? ", today" : ""}, ${ATT_LABEL[d.status]}${d.eligible ? ". Click to change." : ". Not available for attendance."}"
        >
          <span class="dow">${d.weekday}</span>
          <span class="dnum">${Number(d.date.slice(8, 10))}</span>
          <span class="status-label">${ATT_LABEL[d.status]}</span>
          ${state.attendance.isHourly ? `<input class="up-att-hours" type="number" min="0" step="0.25" value="${Number(d.hours_worked || 0)}" ${d.eligible ? "" : "disabled"} aria-label="Hours worked on ${d.date}">` : ""}
        </div>
      `).join("");
  }

  async function saveAttendanceHours(index, input) {
    const day = state.attendance.days[index];
    const hours = Number(input.value);
    if (!Number.isFinite(hours) || hours < 0) {
      showToast("Enter a valid non-negative number of hours.", "error");
      input.value = day.hours_worked || 0;
      return;
    }
    const previous = day.hours_worked || 0;
    day.hours_worked = hours;
    try {
      await apiSend(`/people/${state.attendance.personId}/attendance`, "POST", {
        date: day.date,
        status: day.status,
        hours_worked: hours
      });
      day.recorded = day.status !== "unmarked" || hours > 0;
      updateAttendanceCompletion();
    } catch (err) {
      day.hours_worked = previous;
      day.recorded = previous > 0 || day.status !== "unmarked";
      input.value = previous;
      showToast(err.message || "Unable to save hours worked.", "error");
    }
  }

  async function cycleAttendanceDay(index) {
    const day =
      state.attendance.days[index];
    if (!day.eligible) return;

    const nextStatus =
      ATT_CYCLE[
        (ATT_CYCLE.indexOf(day.status) + 1) %
        ATT_CYCLE.length
      ];

    const previousStatus =
      day.status;
    const previousRecorded = day.recorded;

    day.status = nextStatus;

    renderAttendanceGrid();

    try {
      await apiSend(
        `/people/${state.attendance.personId}/attendance`,
        "POST",
        {
          date: day.date,
          status: nextStatus,
          hours_worked: day.hours_worked || 0
        }
      );
      day.recorded = nextStatus !== "unmarked" || Number(day.hours_worked || 0) > 0;
      updateAttendanceCompletion();
    } catch (err) {
      day.status = previousStatus;
      day.recorded = previousRecorded;

      renderAttendanceGrid();

      showToast(
        "Unable to update attendance.",
        "error"
      );
    }
  }

  function closeAttendanceModal() {
    restoreModalFocus(
      els.attendanceModal
    );

    els.attendanceOverlay.hidden = true;
    els.attendanceModal.hidden = true;

    els.attendanceModal.setAttribute(
      "aria-hidden",
      "true"
    );

    // Refresh drawer summary since attendance may have changed.
    if (state.selectedPersonId) {
      openDrawer(
        state.selectedPersonId
      );
    }
  }

  // ---------------------------------------------------------------------
  // PAYMENT PREPARATION MODAL
  // ---------------------------------------------------------------------
  async function openPaymentModal(personId, handoff = null) {
    state.selectedPersonId = personId;
    rememberModalTrigger(
      els.paymentModal,
      document.activeElement
    );

    try {
      syncMainContentBounds();
      els.paymentIgnoreRules.checked = false;
      const employee = await apiGet(`/people/${personId}`);
      const contractMode = Boolean(handoff) || String(employee.employment_type || "").toLowerCase() === "contract";
      const [preview, contracts] = await Promise.all([
        apiGet(`/people/${personId}/payment-preview`),
        contractMode ? apiGet(`/people/${personId}/construction-contracts`) : Promise.resolve([])
      ]);

      state.payment = {
        personId,
        preview,
        employee,
        deductions: [],
        periodStart: preview.period_start,
        periodEnd: preview.period_end,
        ignoreRules: false,
        contractMode,
        contracts,
        contractAmounts: {},
        editingContractActivityId: null,
        handoff: handoff ? { ...handoff, employee } : null,
        requestId: null,
        requestFingerprint: null,
      };

      els.paymentType.value = "advance";
      els.paymentAmountNow.value = "";
      els.paymentDeductFromPeriod.checked = true;
      els.paymentNote.value = "";
      els.paymentPeriodStart.value = preview.period_start;
      els.paymentPeriodEnd.value = preview.period_end;
      els.salaryAmountNow.value = Number(preview.remaining_payable || 0).toFixed(2);
      delete els.salaryAmountNow.dataset.preCreditValue;
      els.salaryAmountNow.dataset.userEdited = "false";
      els.applyPayrollCredit.checked = false;
      els.payrollOverdraftAction.value = "carry_forward";
      els.applyContractCredit.checked = false;
      els.contractOverdraftAction.value = "carry_forward";
      els.contractWarningModal.hidden = true;
      els.contractWarningOverlay.hidden = true;
      const projectCompletion = (preview.payment_frequency || "").toLowerCase() === "project completion";
      els.paymentEarlyFields.hidden = !projectCompletion && preview.period_end <= new Date().toISOString().slice(0, 10);
      els.contractPaymentFields.hidden = !state.payment.contractMode;
      els.salaryPeriodFields.hidden = state.payment.contractMode;
      if (!state.payment.contractMode) {
        els.salaryPeriodFields.hidden = !els.paymentEarlyFields.hidden;
      }
      els.paymentSummary.hidden = state.payment.contractMode;
      els.deductionsList.closest(".up-deductions").hidden = state.payment.contractMode || !els.paymentEarlyFields.hidden;
      els.paymentTotals.hidden = state.payment.contractMode;
      const deductWrap = root.querySelector("#upEarlyPaymentDeductWrap");
      if (deductWrap) deductWrap.hidden = projectCompletion;
      els.paymentIgnoreRules.closest(".up-field").hidden = !els.paymentEarlyFields.hidden;
      if (state.payment.contractMode) {
        els.paymentEarlyFields.hidden = true;
        els.paymentIgnoreRules.closest(".up-field").hidden = true;
        renderContractActivities(handoff?.activity_id, employee);
      }
      els.paymentPeriodLabel.textContent =
        state.payment.contractMode
          ? `Construction contracts · ${employee.name}`
          : `${preview.period_start} to ${preview.period_end}`;

      renderPaymentSummary();
      renderDeductions();
      renderPaymentTotals();

      els.paymentOverlay.hidden = false;
      els.paymentModal.hidden = false;

      els.paymentModal.setAttribute(
        "aria-hidden",
        "false"
      );
    } catch (err) {
      if (handoff) {
        state.payment = { ...state.payment, handoff };
        returnFromPaymentHandoff(`Unable to open the payment modal: ${err.message || "unknown error"}`);
        return;
      }
      showToast(
        err.message || "Unable to prepare payment preview.",
        "error"
      );
    }
  }

  function renderContractActivities(preselectedId, employee) {
    const contracts = state.payment.contracts;
    const creditBalance = Number(employee?.contract_credit_balance || 0);
    els.contractCreditSummary.innerHTML = `
      <strong>Available contract credit: ${money(creditBalance)}</strong>
      <span>Credit is applied only when selected. Carried overdrafts remain available for other contracts.</span>
    `;
    els.contractActivityList.innerHTML = contracts.map(contract => {
      const status = contract.completed ? "Completed" : "In progress";
      const paid = Number(contract.paid_amount || 0);
      const remainder = Number(contract.remaining_amount || 0);
      const selected = String(contract.id) === String(preselectedId) && remainder > 0;
      const selectedForEarlyPayment = selected && !contract.completed;
      if (selected && !Object.prototype.hasOwnProperty.call(state.payment.contractAmounts, contract.id)) {
        state.payment.contractAmounts[contract.id] = remainder;
      }
      const selectedForPayment = selected;
      const enteredAmount = state.payment.contractAmounts[contract.id];
      const history = (contract.payment_history || []).map(payment => {
        const early = Boolean(payment.early_payment);
        const carried = Number(payment.overpayment || 0) > 0 && payment.overpayment_action === "carry_forward";
        const discarded = Number(payment.overpayment || 0) > 0 && payment.overpayment_action === "discard";
        const dateLabel = formatContractPaymentDate(payment.paid_on);
        return `
          <div class="up-contract-history-entry ${carried ? "is-carry-forward" : early ? "is-early" : "is-normal"}">
            <div class="up-contract-history-heading">
              <span class="up-contract-history-kind">${early ? "Early payment" : carried ? "Payment + carried overdraft" : "Contract payment"}</span>
              <time>${escapeHtml(dateLabel)}</time>
            </div>
            <span>Cash paid ${money(payment.cash_amount)}</span>
            ${Number(payment.credit_used || 0) > 0 ? `<span class="up-contract-history-credit">Credit applied ${money(payment.credit_used)}</span>` : ""}
            ${carried ? `<span class="up-contract-history-carry">Overdraft ${money(payment.overpayment)} carried forward to contract credit</span>` : ""}
            ${discarded ? `<span class="up-contract-history-discard">Overdraft ${money(payment.overpayment)} discarded</span>` : ""}
          </div>
        `;
      }).join("");
      return `
        <article class="up-contract-activity ${!contract.completed ? "is-incomplete" : ""}">
          <div class="up-contract-activity-select">
            <input id="up-contract-select-${escapeHtml(contract.id)}" type="checkbox" class="up-contract-select" data-activity-id="${escapeHtml(contract.id)}" ${selectedForPayment && contract.completed ? "checked" : ""} ${!contract.completed || remainder <= 0 ? "disabled" : ""}>
            <label for="up-contract-select-${escapeHtml(contract.id)}" class="up-check-card"><span class="up-check-indicator" aria-hidden="true"></span><span class="up-check-copy"><strong>Settle completed activity</strong><small>Include this activity in this payment</small></span></label>
          </div>
          <div class="up-contract-activity-main">
            <strong>${escapeHtml(contract.title)}</strong>
            <small>${escapeHtml(contract.site)} · <span class="${contract.completed ? "up-contract-status-complete" : "up-contract-status-pending"}">${status}</span>${contract.terminated ? " · Contract closed" : ""}</small>
            <small>Contract ${money(contract.amount)} · Paid ${money(paid)} · Remaining ${money(remainder)}</small>
            ${!contract.completed && remainder > 0 ? `<label class="up-contract-early-option"><input type="checkbox" class="up-contract-early-select" data-activity-id="${escapeHtml(contract.id)}" ${selectedForEarlyPayment ? "checked" : ""}><span><strong>Record an early payment</strong><small>Early payment is deducted from the balance when this activity is completed.</small></span></label>` : ""}
            <div class="up-contract-history">${history || `<span class="up-contract-history-empty">No payments recorded for this activity.</span>`}</div>
          </div>
          <div class="up-contract-amount-control">
            <span class="up-contract-amount-label">${Number.isFinite(Number(enteredAmount)) ? `Cash: ${money(enteredAmount)}` : "No amount entered"}</span>
            <button type="button" class="up-btn up-btn-secondary up-btn-sm" data-action="edit-contract-amount" data-activity-id="${escapeHtml(contract.id)}" ${remainder <= 0 ? "disabled" : ""}>${Number.isFinite(Number(enteredAmount)) ? "Edit amount" : "Enter amount"}</button>
          </div>
        </article>
      `;
    }).join("") || `<p class="up-muted">No construction contract activities are assigned to this employee.</p>`;
    syncContractPaymentSelections();
    renderContractPaymentCreditPreview();
  }

  function formatContractPaymentDate(value) {
    if (!value) return "Date not recorded";
    const parsed = new Date(`${value}T00:00:00`);
    return Number.isNaN(parsed.getTime())
      ? String(value)
      : new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric" }).format(parsed);
  }

  function openContractAmountModal(activityId) {
    const contract = state.payment.contracts.find(row => String(row.id) === String(activityId));
    if (!contract) {
      showToast("The selected contract activity could not be found.", "error");
      return;
    }
    state.payment.editingContractActivityId = String(activityId);
    const remaining = Math.max(0, Number(contract.remaining_amount) || 0);
    const amount = Object.prototype.hasOwnProperty.call(state.payment.contractAmounts, activityId)
      ? state.payment.contractAmounts[activityId]
      : remaining;
    els.contractAmountTitle.textContent = `${contract.title} · ${contract.site}`;
    els.contractAmountDetails.innerHTML = `
      <div><span>Contract value</span><strong>${money(contract.amount)}</strong></div>
      <div><span>Already paid</span><strong>${money(contract.paid_amount)}</strong></div>
      <div><span>Remaining before payment</span><strong>${money(remaining)}</strong></div>
      <div class="is-credit"><span>Available employee contract credit</span><strong>${money(state.payment.employee?.contract_credit_balance || 0)}</strong></div>
    `;
    els.contractAmountInput.value = Number(amount).toFixed(2);
    updateContractAmountPreview();
    rememberModalTrigger(
      els.contractAmountModal,
      els.contractActivityList.querySelector(
        `[data-action="edit-contract-amount"][data-activity-id="${CSS.escape(String(activityId))}"]`
      )
    );
    closePaymentModal();
    syncMainContentBounds();
    els.contractAmountOverlay.hidden = false;
    els.contractAmountModal.hidden = false;
    els.contractAmountModal.setAttribute("aria-hidden", "false");
    els.contractAmountInput.focus();
    els.contractAmountInput.select();
  }

  function closeContractAmountModal(returnToPayment = true) {
    restoreModalFocus(els.contractAmountModal);
    els.contractAmountOverlay.hidden = true;
    els.contractAmountModal.hidden = true;
    els.contractAmountModal.setAttribute("aria-hidden", "true");
    if (returnToPayment && state.payment.contractMode) {
      syncMainContentBounds();
      els.paymentOverlay.hidden = false;
      els.paymentModal.hidden = false;
      els.paymentModal.setAttribute("aria-hidden", "false");
    }
  }

  function updateContractAmountPreview() {
    const contract = state.payment.contracts.find(
      row => String(row.id) === String(state.payment.editingContractActivityId)
    );
    if (!contract) return;
    const cash = Math.max(0, Number(els.contractAmountInput.value) || 0);
    const remaining = Math.max(0, Number(contract.remaining_amount) || 0);
    const availableCredit = els.applyContractCredit.checked
      ? Math.max(0, Number(state.payment.employee?.contract_credit_balance) || 0)
      : 0;
    const creditUsed = Math.min(availableCredit, Math.max(0, remaining - cash));
    const overdraft = Math.max(0, cash + creditUsed - remaining);
    const balanceAfter = Math.max(0, remaining - cash - creditUsed);
    const carry = els.contractOverdraftAction.value === "carry_forward";
    els.contractAmountPreview.className =
      `up-contract-amount-preview${overdraft ? carry ? " is-carry-forward" : " is-overdraft" : creditUsed ? " is-credit" : " is-normal"}`;
    els.contractAmountPreview.innerHTML = `
      <div><span>Cash payment</span><strong>${money(cash)}</strong></div>
      <div><span>Contract credit applied</span><strong>${money(creditUsed)}</strong></div>
      <div><span>Balance after payment</span><strong>${money(balanceAfter)}</strong></div>
      ${overdraft ? `<div class="up-contract-overdraft-callout"><span>Overdraft ${carry ? "carried forward as credit" : "discarded"}</span><strong>${money(overdraft)}</strong></div>` : ""}
    `;
  }

  function saveContractAmount() {
    const activityId = state.payment.editingContractActivityId;
    const contract = state.payment.contracts.find(row => String(row.id) === String(activityId));
    const amount = Number(els.contractAmountInput.value);
    if (!contract || !Number.isFinite(amount) || amount < 0) {
      showToast("Enter a valid non-negative cash payment amount.", "error");
      return;
    }
    state.payment.contractAmounts[activityId] = amount;
    const regular = els.contractActivityList.querySelector(
      `.up-contract-select[data-activity-id="${CSS.escape(activityId)}"]`
    );
    const early = els.contractActivityList.querySelector(
      `.up-contract-early-select[data-activity-id="${CSS.escape(activityId)}"]`
    );
    if (contract.completed && regular) regular.checked = true;
    if (!contract.completed && early) early.checked = true;
    state.payment.confirmedContractOverpaymentFingerprint = null;
    closeContractAmountModal(false);
    const amountButton = els.contractActivityList.querySelector(
      `[data-action="edit-contract-amount"][data-activity-id="${CSS.escape(activityId)}"]`
    );
    if (amountButton) {
      amountButton.textContent = "Edit amount";
      if (amountButton.previousElementSibling) {
        amountButton.previousElementSibling.textContent = `Cash: ${money(amount)}`;
      }
    }
    renderContractPaymentCreditPreview();
    syncMainContentBounds();
    els.paymentOverlay.hidden = false;
    els.paymentModal.hidden = false;
    els.paymentModal.setAttribute("aria-hidden", "false");
  }

  function syncContractPaymentSelections() {
    state.payment.contracts.forEach(contract => {
      const regular = els.contractActivityList.querySelector(
        `.up-contract-select[data-activity-id="${CSS.escape(String(contract.id))}"]`
      );
      const early = els.contractActivityList.querySelector(
        `.up-contract-early-select[data-activity-id="${CSS.escape(String(contract.id))}"]`
      );
      if (regular) regular.checked = Boolean(contract.completed && regular.checked);
      if (early) early.checked = Boolean(!contract.completed && early.checked);
    });
  }

  function renderContractPaymentCreditPreview() {
    if (!els.contractPaymentCreditPreview) return;
    const allocations = selectedContractAllocations();
    let remainingCredit = els.applyContractCredit.checked
      ? Math.max(0, Number(state.payment.employee?.contract_credit_balance) || 0)
      : 0;
    let applied = 0;
    let overdraft = 0;
    const cash = allocations.reduce((sum, item) => sum + item.amount, 0);
    allocations.forEach(item => {
      const contract = state.payment.contracts.find(row => String(row.id) === item.activity_id);
      const remaining = Math.max(0, Number(contract?.remaining_amount) || 0);
      const credit = Math.min(remainingCredit, Math.max(0, remaining - item.amount));
      remainingCredit -= credit;
      applied += credit;
      overdraft += Math.max(0, item.amount + credit - remaining);
    });
    const carried = overdraft && els.contractOverdraftAction.value === "carry_forward" ? overdraft : 0;
    const discarded = overdraft && !carried ? overdraft : 0;
    els.contractPaymentCreditPreview.className =
      `up-contract-credit-preview${overdraft ? carried ? " has-carry-forward" : " has-overdraft" : applied ? " has-credit" : ""}`;
    els.contractPaymentCreditPreview.innerHTML = `
      <div><span>Selected cash payment</span><strong>${money(cash)}</strong></div>
      <div><span>Existing credit applied</span><strong>${money(applied)}</strong></div>
      <div><span>Credit remaining afterward</span><strong>${money(Math.max(0, remainingCredit + carried))}</strong></div>
      ${carried ? `<div class="up-contract-overdraft-callout"><span>Overdraft carried forward for other contracts</span><strong>${money(carried)}</strong></div>` : ""}
      ${discarded ? `<div class="up-contract-overdraft-discard"><span>Overdraft to be discarded</span><strong>${money(discarded)}</strong></div>` : ""}
    `;
  }

  async function refreshPaymentPreview() {
    if (!state.payment.personId) return;
    state.payment.ignoreRules = els.paymentIgnoreRules.checked;
    const start = els.paymentPeriodStart.value || state.payment.periodStart;
    const end = els.paymentPeriodEnd.value || state.payment.periodEnd;
    if (!start || !end || end < start) {
      showToast("Choose a valid payment period.", "error");
      return;
    }
    const preview = await apiGet(
      `/people/${state.payment.personId}/payment-preview?ignore_rules=${state.payment.ignoreRules}&period_start=${encodeURIComponent(start)}&period_end=${encodeURIComponent(end)}`
    );
    state.payment.preview = preview;
    state.payment.periodStart = preview.period_start;
    state.payment.periodEnd = preview.period_end;
    if (els.applyPayrollCredit.checked) {
      els.applyPayrollCredit.checked = false;
      delete els.salaryAmountNow.dataset.preCreditValue;
    }
    els.paymentPeriodLabel.textContent = `${preview.period_start} to ${preview.period_end}`;
    syncDefaultSalaryAmount();
    renderPaymentSummary();
    renderPaymentTotals();
  }

  function renderPaymentSummary() {
    const pv =
      state.payment.preview;

    els.paymentSummary.innerHTML = `
      <div class="line">
        <span>Payment basis</span>
        <span>
          ${escapeHtml(pv.payment_basis || "—")}
          ·
          ${escapeHtml(pv.payment_frequency || "—")}
        </span>
      </div>

      <div class="line">
        <span>Days expected</span>
        <span>${pv.days_expected}</span>
      </div>

      <div class="line">
        <span>Present</span>
        <span>${pv.days_present}</span>
      </div>

      <div class="line">
        <span>Absent</span>
        <span>${pv.days_absent}</span>
      </div>

      <div class="line">
        <span>Leave</span>
        <span>${pv.days_leave}</span>
      </div>

      <div class="line total">
        <span>Gross amount</span>
        <span>${money(pv.gross_amount)}</span>
      </div>

      <div class="line">
        <span>Attendance adjustment</span>
        <span>${money(pv.attendance_adjustment)}</span>
      </div>

      <div class="explain">
        ${escapeHtml(pv.explanation)}
      </div>
    `;
  }

  function renderDeductions() {
    const types =
      state.meta.deduction_types;

    els.deductionsList.innerHTML =
      state.payment.deductions.map((d, idx) => `
        <div
          class="up-deduction-row"
          data-index="${idx}"
        >
          <select class="up-deduction-type">
            ${types.map(t => `
              <option
                value="${t}"
                ${t === d.type ? "selected" : ""}
              >
                ${t}
              </option>
            `).join("")}
          </select>

          <input
            type="number"
            class="up-deduction-amount"
            min="0"
            value="${d.amount || 0}"
            placeholder="Amount"
          >

          <input
            type="text"
            class="up-deduction-note"
            value="${escapeHtml(d.note || "")}"
            placeholder="Note (optional)"
          >

          <button
            type="button"
            class="up-icon-btn up-remove-deduction"
            aria-label="Remove deduction"
          >
            ✕
          </button>
        </div>
      `).join("") ||
      `<p class="up-muted">No deductions added.</p>`;

    els.deductionsList
      .querySelectorAll(".up-deduction-row")
      .forEach(row => {
        const idx =
          Number(row.dataset.index);

        row.querySelector(
          ".up-deduction-type"
        ).addEventListener(
          "change",
          e => {
            state.payment.deductions[idx].type =
              e.target.value;
          }
        );

        row.querySelector(
          ".up-deduction-amount"
        ).addEventListener(
          "input",
          e => {
            state.payment.deductions[idx].amount =
              Number(e.target.value) || 0;
            syncDefaultSalaryAmount();
            renderPaymentTotals();
          }
        );

        row.querySelector(
          ".up-deduction-note"
        ).addEventListener(
          "input",
          e => {
            state.payment.deductions[idx].note =
              e.target.value;
          }
        );

        row.querySelector(
          ".up-remove-deduction"
        ).addEventListener(
          "click",
          () => {
            state.payment.deductions.splice(
              idx,
              1
            );

            syncDefaultSalaryAmount();
            renderDeductions();
            renderPaymentTotals();
          }
        );
      });
  }

  function syncDefaultSalaryAmount() {
    if (els.salaryAmountNow.dataset.userEdited === "true") return;
    const deductionsTotal = state.payment.deductions.reduce(
      (sum, deduction) => sum + (Number(deduction.amount) || 0),
      0
    );
    const payrollCredit = els.applyPayrollCredit.checked
      ? Number(state.payment.preview.payroll_credit_balance || 0)
      : 0;
    els.salaryAmountNow.value = Math.max(
      0,
      Number(state.payment.preview.remaining_payable || 0) - deductionsTotal - payrollCredit
    ).toFixed(2);
  }

  function addDeductionRow() {
    state.payment.deductions.push({
      type: state.meta.deduction_types[0],
      amount: 0,
      note: ""
    });

    renderDeductions();
    renderPaymentTotals();
  }

  function renderPaymentTotals() {
    const pv =
      state.payment.preview;

    const deductionsTotal =
      state.payment.deductions.reduce(
        (sum, d) =>
          sum + (Number(d.amount) || 0),
        0
      );

    const periodPayable = Math.max(
      0,
      pv.gross_amount + pv.attendance_adjustment
        - (pv.prior_period_deductions || 0)
        - (pv.prior_period_paid || 0)
    );
    const isEarly = !els.paymentEarlyFields.hidden;
    const earlyAmount = Number(els.paymentAmountNow.value) || 0;
    const salaryAmount = Number(els.salaryAmountNow.value) || 0;
    const salaryCredit = els.applyPayrollCredit.checked
      ? Math.min(Number(pv.payroll_credit_balance || 0), Math.max(0, periodPayable - deductionsTotal - salaryAmount))
      : 0;
    const salaryRemaining = Math.max(0, periodPayable - deductionsTotal - salaryCredit);
    const salaryOverpayment = Math.max(0, salaryAmount - salaryRemaining);
    const net = isEarly
      ? earlyAmount
      : salaryAmount;

    els.paymentTotals.innerHTML = `
      <div class="line">
        <span>Gross</span>
        <span>${money(pv.gross_amount)}</span>
      </div>

      <div class="line">
        <span>Attendance adjustment</span>
        <span>${money(pv.attendance_adjustment)}</span>
      </div>

      ${pv.prior_period_deductions ? `<div class="line"><span>Previous deductions</span><span>${money(pv.prior_period_deductions)}</span></div>` : ""}
      ${pv.prior_period_paid ? `<div class="line"><span>Previously paid for this period</span><span>${money(pv.prior_period_paid)}</span></div>` : ""}

      ${isEarly
        ? `<div class="line"><span>Current remaining payable</span><span>${money(periodPayable)}</span></div>
           <div class="line"><span>Early payment type</span><span>${escapeHtml(els.paymentType.value)}</span></div>`
        : `<div class="line"><span>Other deductions</span><span>${money(deductionsTotal)}</span></div>
           <div class="line"><span>Payroll credit applied</span><span>${money(salaryCredit)}</span></div>
           <div class="line"><span>Remaining amount due before this payment</span><span>${money(salaryRemaining)}</span></div>
           ${salaryOverpayment ? `<div class="line"><span>Overpayment to ${escapeHtml(els.payrollOverdraftAction.value === "carry_forward" ? "carry forward" : "discard")}</span><span>${money(salaryOverpayment)}</span></div>` : ""}`}

      <div class="line net">
        <span>${isEarly ? "Amount paid now" : "Salary paid now"}</span>
        <span>${money(net)}</span>
      </div>
    `;
  }

  function onEarlyPaymentTypeChange() {
    els.paymentDeductFromPeriod.checked = els.paymentType.value !== "award";
    renderPaymentTotals();
  }

  function closePaymentModal() {
    restoreModalFocus(
      els.paymentModal
    );

    els.paymentOverlay.hidden = true;
    els.paymentModal.hidden = true;

    els.paymentModal.setAttribute(
      "aria-hidden",
      "true"
    );
  }

  function closeContractWarning() {
    restoreModalFocus(els.contractWarningModal);
    els.contractWarningOverlay.hidden = true;
    els.contractWarningModal.hidden = true;
    els.contractWarningModal.setAttribute("aria-hidden", "true");
  }

  function openPayrollSettings() {
    syncMainContentBounds();
    const trigger = root.querySelector('[data-action="open-payroll-settings"]');
    rememberModalTrigger(els.payrollSettingsModal, trigger);
    els.payrollSettingsOverlay.hidden = false;
    els.payrollSettingsModal.hidden = false;
    els.payrollSettingsModal.setAttribute("aria-hidden", "false");
    $("upPayrollWeekday").focus();
  }

  function closePayrollSettings() {
    restoreModalFocus(els.payrollSettingsModal);
    els.payrollSettingsOverlay.hidden = true;
    els.payrollSettingsModal.hidden = true;
    els.payrollSettingsModal.setAttribute("aria-hidden", "true");
  }

  function activatePayrollRuleTab(frequency, moveFocus = false) {
    root.querySelectorAll("[data-payroll-tab]").forEach(tab => {
      const selected = tab.dataset.payrollTab === frequency;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      if (selected && moveFocus) tab.focus();
    });
    root.querySelectorAll("[data-payroll-panel]").forEach(panel => {
      panel.hidden = panel.dataset.payrollPanel !== frequency;
    });
  }

  function updateAbsenceAmountState(frequency) {
    const mode = root.querySelector(`[data-absence-mode="${frequency}"]`);
    const amount = root.querySelector(`[data-absence-amount="${frequency}"]`);
    amount.disabled = mode.value !== "fixed";
  }

  // ---------------------------------------------------------------------
  // REVIEW STEP
  // ---------------------------------------------------------------------
  function openReviewModal() {
    const pv =
      state.payment.preview;

    const deductionsTotal =
      state.payment.deductions.reduce(
        (sum, d) =>
          sum + (Number(d.amount) || 0),
        0
      );

    const isEarly = !els.paymentEarlyFields.hidden;
    if (state.payment.contractMode) {
      const allocations = selectedContractAllocations();
      if (!allocations.length) {
        showToast("Select at least one construction activity and enter a payment amount.", "error");
        return;
      }
      const cashTotal = allocations.reduce((sum, item) => sum + item.amount, 0);
      const employee = state.payment.employee;
      const allContractsTotal = state.payment.contracts.reduce(
        (sum, contract) => sum + Math.max(0, Number(contract.amount) || 0),
        0
      );
      const allocationFingerprint = JSON.stringify(allocations);
      if (
        cashTotal > allContractsTotal &&
        state.payment.confirmedContractOverpaymentFingerprint !== allocationFingerprint
      ) {
        els.contractWarningBody.textContent =
          `The cash payment of ${money(cashTotal)} is greater than the total value of all assigned contracts (${money(allContractsTotal)}). Confirm only if this excess is intentional.`;
        rememberModalTrigger(els.contractWarningModal, root.querySelector('[data-action="review-payment"]'));
        syncMainContentBounds();
        els.contractWarningOverlay.hidden = false;
        els.contractWarningModal.hidden = false;
        els.contractWarningModal.setAttribute("aria-hidden", "false");
        return;
      }
      let availableContractCredit = els.applyContractCredit.checked
        ? Number(employee.contract_credit_balance || 0)
        : 0;
      let totalContractCreditUsed = 0;
      let totalContractOverpayment = 0;
      const contractRows = allocations.map(item => {
        const contract = state.payment.contracts.find(row => String(row.id) === item.activity_id);
        const remaining = Number(contract?.remaining_amount || 0);
        const creditUsed = Math.min(availableContractCredit, Math.max(0, remaining - item.amount));
        availableContractCredit -= creditUsed;
        totalContractCreditUsed += creditUsed;
        const overpayment = Math.max(0, item.amount + creditUsed - remaining);
        totalContractOverpayment += overpayment;
        const status = item.early_payment
          ? "Early payment"
          : overpayment && els.contractOverdraftAction.value === "carry_forward"
            ? "Payment + carried overdraft"
            : "Normal contract payment";
        const carry = overpayment && els.contractOverdraftAction.value === "carry_forward";
        const discard = overpayment && els.contractOverdraftAction.value === "discard";
        return `
          <div class="up-contract-review-row ${item.early_payment ? "is-early" : carry ? "is-carry-forward" : "is-normal"}">
            <div class="up-contract-review-heading"><strong>${escapeHtml(contract ? contract.title : item.activity_id)}</strong><span>${status}</span></div>
            <div class="up-contract-review-values"><span>Cash ${money(item.amount)}</span><span>Balance before ${money(remaining)}</span>${creditUsed ? `<span class="is-credit">Credit applied ${money(creditUsed)}</span>` : ""}</div>
            ${carry ? `<div class="up-contract-review-carry">Overdraft ${money(overpayment)} will carry forward for other contracts.</div>` : ""}
            ${discard ? `<div class="up-contract-review-discard">Overdraft ${money(overpayment)} will be discarded and recorded.</div>` : ""}
          </div>
        `;
      });
      els.reviewBody.innerHTML = `
        <div class="up-dl">
          ${dlRow("Employee", employee.name)}
          ${dlRow("Activities selected", String(allocations.length))}
          ${contractRows.join("")}
          ${dlRow("Cash payment total", money(cashTotal))}
          ${dlRow("Contract credit applied", money(totalContractCreditUsed))}
          ${totalContractOverpayment ? `<div class="up-contract-review-total-overdraft ${els.contractOverdraftAction.value === "carry_forward" ? "is-carry-forward" : "is-discarded"}">Total overdraft ${money(totalContractOverpayment)} · ${els.contractOverdraftAction.value === "carry_forward" ? "carried forward for other contracts" : "discarded and retained in history"}</div>` : ""}
        </div>
      `;
      rememberModalTrigger(els.reviewModal, root.querySelector('[data-action="review-payment"]'));
      closePaymentModal();
      syncMainContentBounds();
      els.reviewOverlay.hidden = false;
      els.reviewModal.hidden = false;
      els.reviewModal.setAttribute("aria-hidden", "false");
      return;
    }

    const periodPayable = Math.max(
      0,
      pv.gross_amount + pv.attendance_adjustment
        - (pv.prior_period_deductions || 0)
        - (pv.prior_period_paid || 0)
    );
    const salaryAmount = Number(els.salaryAmountNow.value) || 0;
    const salaryCreditApplied = els.applyPayrollCredit.checked
      ? Math.min(Number(pv.payroll_credit_balance || 0), Math.max(0, periodPayable - deductionsTotal - salaryAmount))
      : 0;
    const salaryRemaining = Math.max(0, periodPayable - deductionsTotal - salaryCreditApplied);
    const salaryOverpayment = Math.max(0, salaryAmount - salaryRemaining);
    const net = isEarly
      ? Number(els.paymentAmountNow.value) || 0
      : salaryAmount;
    if (isEarly && net <= 0) {
      showToast("Enter an amount greater than zero.", "error");
      return;
    }
    if (isEarly && els.paymentDeductFromPeriod.checked && net > periodPayable) {
      showToast("The period deduction cannot exceed the remaining payable amount.", "error");
      return;
    }
    if (!isEarly && net <= 0 && salaryCreditApplied <= 0) {
      showToast("Enter a salary payment amount or apply available payroll credit.", "error");
      return;
    }

    const person =
      state.people.find(
        p => p.id === state.payment.personId
      );

    // Review is opened from the payment modal.
    // Remember the review button so focus can return there.
    const reviewTrigger =
      root.querySelector(
        '[data-action="review-payment"]'
      );

    rememberModalTrigger(
      els.reviewModal,
      reviewTrigger
    );

    els.reviewBody.innerHTML = `
      <div class="up-dl">
        ${dlRow(
          "Person",
          person ? person.name : ""
        )}

        ${dlRow(
          "Employment type",
          person ? person.employment_type : ""
        )}

        ${dlRow(
          "Payment period",
          `${state.payment.periodStart} to ${state.payment.periodEnd}`
        )}

        ${dlRow(
          "Payment frequency",
          pv.payment_frequency
        )}

        ${isEarly ? dlRow("Payment type", els.paymentType.value) : ""}
        ${isEarly ? dlRow("Payment note", els.paymentNote.value.trim() || "—") : ""}

        ${dlRow(
          "Gross amount",
          money(pv.gross_amount)
        )}

        ${dlRow(
          "Present / Absent / Leave",
          `${pv.days_present} / ${pv.days_absent} / ${pv.days_leave}`
        )}

        ${dlRow(
          "Attendance adjustment",
          money(pv.attendance_adjustment)
        )}

        ${pv.prior_period_deductions ? dlRow(
          "Previous deductions",
          money(pv.prior_period_deductions)
        ) : ""}
        ${pv.prior_period_paid ? dlRow("Previously paid for this period", money(pv.prior_period_paid)) : ""}

        ${!isEarly ? dlRow(
          "Other deductions",
          money(deductionsTotal)
        ) : ""}
        ${!isEarly ? dlRow("Payroll credit applied", money(salaryCreditApplied)) : ""}
        ${!isEarly ? dlRow("Remaining amount due before payment", money(salaryRemaining)) : ""}
        ${salaryOverpayment ? dlRow(
          "Overpayment handling",
          `${money(salaryOverpayment)} · ${els.payrollOverdraftAction.value === "carry_forward" ? "carry forward as payroll credit" : "discard and retain in history"}`
        ) : ""}

        ${isEarly && els.paymentDeductFromPeriod.checked ? dlRow(
          "Deduct from period payable",
          money(net)
        ) : ""}

        ${dlRow(
          isEarly ? "Amount paid now" : "Salary paid now",
          money(net)
        )}
      </div>
    `;

    closePaymentModal();

    syncMainContentBounds();
    els.reviewOverlay.hidden = false;
    els.reviewModal.hidden = false;

    els.reviewModal.setAttribute(
      "aria-hidden",
      "false"
    );
  }

  function closeReviewModal(returnToOrigin = true) {
    restoreModalFocus(
      els.reviewModal
    );

    els.reviewOverlay.hidden = true;
    els.reviewModal.hidden = true;

    els.reviewModal.setAttribute(
      "aria-hidden",
      "true"
    );
    if (returnToOrigin && state.payment.handoff) {
      returnFromPaymentHandoff();
    } else if (returnToOrigin) {
      syncMainContentBounds();
      els.paymentOverlay.hidden = false;
      els.paymentModal.hidden = false;
      els.paymentModal.setAttribute("aria-hidden", "false");
      root.querySelector('[data-action="review-payment"]').focus();
    }
  }

  function selectedContractAllocations() {
    return Array.from(els.contractActivityList.querySelectorAll(".up-contract-select:checked, .up-contract-early-select:checked"))
      .map(checkbox => {
        return {
          activity_id: checkbox.dataset.activityId,
          amount: Number(state.payment.contractAmounts[checkbox.dataset.activityId]),
          early_payment: checkbox.matches(".up-contract-early-select")
        };
      })
      .filter(item => Number.isFinite(item.amount) && (
        item.amount > 0 || (els.applyContractCredit.checked && Number(state.payment.employee?.contract_credit_balance || 0) > 0)
      ));
  }

  function adjustForContractCredit() {
    renderContractPaymentCreditPreview();
    updateContractAmountPreview();
  }

  function adjustForPayrollCredit() {
    if (els.applyPayrollCredit.checked) {
      els.salaryAmountNow.dataset.preCreditValue = els.salaryAmountNow.value;
      syncDefaultSalaryAmount();
    } else if (els.salaryAmountNow.dataset.preCreditValue !== undefined) {
      els.salaryAmountNow.value = els.salaryAmountNow.dataset.preCreditValue;
      delete els.salaryAmountNow.dataset.preCreditValue;
    }
    renderPaymentTotals();
  }

  function returnFromPaymentHandoff(notice = null) {
    const handoff = state.payment.handoff;
    if (!handoff) return;
    state.payment.handoff = null;
    window.sessionStorage.removeItem("constructionPaymentHandoff");
    if (notice) window.sessionStorage.setItem("constructionPaymentNotice", notice);
    if (handoff.return_section) {
      window.sessionStorage.setItem("constructionReturnSection", handoff.return_section);
    }
    const constructionLink = document.querySelector('.sidebar_menu a[data-page="construction"]');
    if (typeof window.loadPage === "function") {
      const navigation = window.loadPage(handoff.return_url, constructionLink, "construction");
      if (navigation && typeof navigation.then === "function") {
        navigation.then(() => setActiveSidebarPage(handoff.return_page || "home"));
      } else {
        setActiveSidebarPage(handoff.return_page || "home");
      }
    } else {
      showToast("Payment flow closed, but the construction page could not be restored.", "error");
    }
  }

  async function confirmPayment() {
    const confirmBtn =
      document.querySelector(
        '[data-action="confirm-payment"]'
      );

    if (!confirmBtn) return;

    confirmBtn.disabled = true;

    const original =
      confirmBtn.textContent;

    confirmBtn.textContent =
      "Preparing payment…";

    try {
      const payload = state.payment.contractMode
        ? {
          contract_allocations: selectedContractAllocations(),
          apply_contract_credit: els.applyContractCredit.checked,
          overdraft_action: els.contractOverdraftAction.value,
          confirm_total_overpayment: state.payment.confirmedContractOverpaymentFingerprint === JSON.stringify(selectedContractAllocations()),
        }
        : {
          period_start:
            state.payment.periodStart,

          period_end:
            state.payment.periodEnd,

          period_label:
            `${state.payment.periodStart} to ${state.payment.periodEnd}`,

          deductions: state.payment.deductions,
          ignore_rules: state.payment.ignoreRules,
          payment_type: els.paymentEarlyFields.hidden ? "salary" : els.paymentType.value,
          amount_paid: els.paymentEarlyFields.hidden
            ? Number(els.salaryAmountNow.value)
            : Number(els.paymentAmountNow.value),
          apply_payroll_credit: els.paymentEarlyFields.hidden && els.applyPayrollCredit.checked,
          overdraft_action: els.payrollOverdraftAction.value,
          deduct_from_period: !els.paymentEarlyFields.hidden && els.paymentDeductFromPeriod.checked,
          note: els.paymentNote.value.trim()
        };
      const fingerprint = JSON.stringify(payload);
      if (!state.payment.requestId || (
        state.payment.requestFingerprint &&
        state.payment.requestFingerprint !== fingerprint
      )) {
        state.payment.requestId = createPaymentRequestId();
      }
      state.payment.requestFingerprint = fingerprint;
      payload.request_id = state.payment.requestId;
      await apiSend(
        `/people/${state.payment.personId}/payments`,
        "POST",
        payload
      );

      state.payment.confirmedContractOverpaymentFingerprint = null;
      if (!state.payment.contractMode) markPersonHandled(state.payment.personId, "payment");
      showToast(
        "Payment recorded.",
        "success"
      );

      closeReviewModal(false);

      if (state.payment.handoff) {
        returnFromPaymentHandoff();
      } else if (state.selectedPersonId) {
        openDrawer(
          state.selectedPersonId
        );
      }

    } catch (err) {
      showToast(
        err.message || "Unable to process payment.",
        "error"
      );
    } finally {
      confirmBtn.disabled = false;
      confirmBtn.textContent =
        original;
    }
  }

  function createPaymentRequestId() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return window.crypto.randomUUID();
    }
    return `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  }

  // ---------------------------------------------------------------------
  // DELETE / DISABLE CONFIRMATION
  // ---------------------------------------------------------------------
  let pendingDeletePersonId = null;

  function openDeleteConfirm(personId, personName) {
    pendingDeletePersonId = personId;

    // The delete button is the element that opened this confirmation.
    const trigger =
      root.querySelector(
        '[data-action="delete-person"]'
      );

    rememberModalTrigger(
      els.confirmModal,
      trigger
    );

    els.confirmTitle.textContent =
      `Delete ${personName}?`;

    els.confirmBody.textContent =
      "This will remove the person from the active organization directory.";

    els.confirmOverlay.hidden = false;
    els.confirmModal.hidden = false;

    els.confirmModal.setAttribute(
      "aria-hidden",
      "false"
    );
  }

  function closeDeleteConfirm() {
    // IMPORTANT:
    // Move focus outside the confirmation modal BEFORE hiding it
    // or applying aria-hidden="true".
    restoreModalFocus(els.confirmModal);

    pendingDeletePersonId = null;

    els.confirmOverlay.hidden = true;
    els.confirmModal.hidden = true;
    els.confirmModal.setAttribute("aria-hidden", "true");
}

  async function confirmDelete() {
    if (!pendingDeletePersonId) return;

    try {
      await apiSend(
        `/people/${pendingDeletePersonId}`,
        "DELETE"
      );

      showToast(
        "Person removed.",
        "success"
      );

      closeDeleteConfirm();
      closeDrawer();

      await loadPeople();
    } catch (err) {
      showToast(
        err.message || "Unable to delete person.",
        "error"
      );
    }
  }

  async function toggleActiveStatus(personId) {
    try {
      const person =
        await apiGet(
          `/people/${personId}`
        );

      const nextStatus =
        person.status === "active"
          ? "inactive"
          : "active";

      await apiSend(
        `/people/${personId}`,
        "PUT",
        { status: nextStatus }
      );

      showToast(
        nextStatus === "active"
          ? "Person re-activated."
          : "Person disabled.",
        "success"
      );

      await loadPeople();

      openDrawer(personId);
    } catch (err) {
      showToast(
        "Unable to change status.",
        "error"
      );
    }
  }

  // ---------------------------------------------------------------------
  // EVENT WIRING
  // ---------------------------------------------------------------------
  function wireEvents() {
    window.addEventListener("resize", syncMainContentBounds);
    window.addEventListener("scroll", syncMainContentBounds, true);
    els.searchInput.addEventListener(
      "input",
      onSearchInput
    );

    els.filterModule.addEventListener(
      "change",
      onModuleFilterChange
    );

    els.filterUnit.addEventListener(
      "change",
      onUnitFilterChange
    );

    els.filterRole.addEventListener(
      "change",
      onRoleFilterChange
    );

    els.filterEmploymentType.addEventListener(
      "change",
      onEmploymentTypeFilterChange
    );

    els.filterGroupBy.addEventListener(
      "change",
      onGroupByChange
    );

    els.errorState
      .querySelector(
        '[data-action="retry-load"]'
      )
      .addEventListener(
        "click",
        loadPeople
      );

    // -------------------------------------------------------------------
    // PEOPLE LIST
    // -------------------------------------------------------------------
    els.peopleList.addEventListener(
      "click",
      e => {
        const row =
          e.target.closest(
            ".up-person-row"
          );

        if (row) {
          handlePersonRow(row.dataset.personId);
        }
      }
    );

    els.peopleList.addEventListener(
      "keydown",
      e => {
        if (
          (e.key === "Enter" ||
            e.key === " ") &&
          e.target.classList.contains(
            "up-person-row"
          )
        ) {
          e.preventDefault();

          handlePersonRow(e.target.dataset.personId);
        }
      }
    );

    root.querySelector('[data-action="open-attendance-mode"]').addEventListener(
      "click", () => setEmployeeMode("attendance")
    );
    root.querySelector('[data-action="open-payment-mode"]').addEventListener(
      "click", () => setEmployeeMode("payment")
    );
    els.cashGroupButton.addEventListener("click", startCashGroupSelection);
    root.querySelector('[data-action="cancel-cash-group"]').addEventListener(
      "click", cancelCashGroupSelection
    );
    root.querySelector('[data-action="confirm-cash-group"]').addEventListener(
      "click", submitCashGroup
    );

    // -------------------------------------------------------------------
    // ADD PERSON
    // -------------------------------------------------------------------
    root.querySelector(
      '[data-action="open-add-person"]'
    ).addEventListener(
      "click",
      openAddPersonForm
    );

    // -------------------------------------------------------------------
    // DRAWER
    // -------------------------------------------------------------------
    els.drawerOverlay.addEventListener(
      "click",
      closeDrawer
    );

    root.querySelector(
      '[data-action="close-drawer"]'
    ).addEventListener(
      "click",
      closeDrawer
    );

    root.querySelector(
      '[data-action="edit-person"]'
    ).addEventListener(
      "click",
      () => {
        if (state.selectedPersonId) {
          openEditPersonForm(
            state.selectedPersonId
          );
        }
      }
    );

    root.querySelector(
      '[data-action="open-attendance"]'
    ).addEventListener(
      "click",
      () => {
        if (state.selectedPersonId) {
          openAttendanceModal(
            state.selectedPersonId
          );
        }
      }
    );

    root.querySelector(
      '[data-action="open-payment"]'
    ).addEventListener(
      "click",
      () => {
        if (state.selectedPersonId) {
          openPaymentModal(
            state.selectedPersonId
          );
        }
      }
    );

    root.querySelector(
      '[data-action="toggle-more"]'
    ).addEventListener(
      "click",
      toggleMoreMenu
    );

    root.querySelector(
      '[data-action="toggle-status"]'
    ).addEventListener(
      "click",
      () => {
        if (state.selectedPersonId) {
          toggleActiveStatus(
            state.selectedPersonId
          );
        }
      }
    );

    root.querySelector(
      '[data-action="delete-person"]'
    ).addEventListener(
      "click",
      () => {
        const person =
          state.people.find(
            p => p.id === state.selectedPersonId
          );

        if (person) {
          openDeleteConfirm(
            person.id,
            person.name
          );
        }
      }
    );

    // -------------------------------------------------------------------
    // ADD / EDIT FORM
    // -------------------------------------------------------------------
    els.formOverlay.addEventListener("click", cancelPersonForm);

    root.querySelectorAll(
      '[data-action="close-form"]'
    ).forEach(
      b => b.addEventListener(
        "click",
        cancelPersonForm
      )
    );

    els.personForm.addEventListener(
      "submit",
      onPersonFormSubmit
    );

    formEls.module.addEventListener(
      "change",
      onModuleSelectChange
    );

    formEls.role.addEventListener(
      "change",
      onRoleSelectChange
    );

    formEls.employmentType.addEventListener(
      "change",
      onEmploymentTypeSelectChange
    );

    formEls.paymentFrequency.addEventListener(
      "change",
      onPaymentFrequencyChange
    );

    // -------------------------------------------------------------------
    // ATTENDANCE
    // -------------------------------------------------------------------
    els.attendanceOverlay.addEventListener(
      "click",
      closeAttendanceModal
    );

    root.querySelectorAll(
      '[data-action="close-attendance"]'
    ).forEach(
      b => b.addEventListener(
        "click",
        closeAttendanceModal
      )
    );

    els.attendanceGrid.addEventListener(
      "click",
      e => {
        if (e.target.closest(".up-att-hours")) return;
        const cell =
          e.target.closest(
            ".up-att-cell"
          );

        if (cell) {
          cycleAttendanceDay(
            Number(cell.dataset.index)
          );
        }
      }
    );

    els.attendanceGrid.addEventListener(
      "keydown",
      e => {
        if (e.target.closest(".up-att-hours")) return;
        const cell =
          e.target.closest(
            ".up-att-cell"
          );

        if (
          cell &&
          (e.key === "Enter" ||
            e.key === " ")
        ) {
          e.preventDefault();

          cycleAttendanceDay(
            Number(cell.dataset.index)
          );
        }
      }
    );
    els.attendanceGrid.addEventListener("change", e => {
      if (!e.target.matches(".up-att-hours")) return;
      const cell = e.target.closest(".up-att-cell");
      if (cell) saveAttendanceHours(Number(cell.dataset.index), e.target);
    });

    // -------------------------------------------------------------------
    // PAYMENT
    // -------------------------------------------------------------------
    els.paymentOverlay.addEventListener(
      "click",
      () => {
        closePaymentModal();
        returnFromPaymentHandoff();
      }
    );

    root.querySelector(
      '[data-action="close-payment"]'
    ).addEventListener(
      "click",
      () => {
        closePaymentModal();
        returnFromPaymentHandoff();
      }
    );

    root.querySelector(
      '[data-action="add-deduction"]'
    ).addEventListener(
      "click",
      addDeductionRow
    );

    root.querySelector(
      '[data-action="review-payment"]'
    ).addEventListener(
      "click",
      openReviewModal
    );
    els.contractWarningOverlay.addEventListener("click", closeContractWarning);
    root.querySelector('[data-action="cancel-contract-warning"]').addEventListener(
      "click",
      closeContractWarning
    );
    root.querySelector('[data-action="confirm-contract-warning"]').addEventListener(
      "click",
      () => {
        state.payment.confirmedContractOverpaymentFingerprint = JSON.stringify(selectedContractAllocations());
        closeContractWarning();
        openReviewModal();
      }
    );
    els.paymentIgnoreRules.addEventListener("change", () => {
      refreshPaymentPreview().catch(err => {
        console.error(err);
        showToast(err.message || "Unable to update payment preview.", "error");
      });
    });
    els.paymentType.addEventListener("change", onEarlyPaymentTypeChange);
    els.paymentAmountNow.addEventListener("input", renderPaymentTotals);
    els.paymentDeductFromPeriod.addEventListener("change", renderPaymentTotals);
    els.salaryAmountNow.addEventListener("input", () => {
      els.salaryAmountNow.dataset.userEdited = "true";
      delete els.salaryAmountNow.dataset.preCreditValue;
      renderPaymentTotals();
    });
    els.applyPayrollCredit.addEventListener("change", adjustForPayrollCredit);
    els.contractActivityList.addEventListener("change", event => {
      if (!event.target.matches(".up-contract-select, .up-contract-early-select")) return;
      const activityId = event.target.dataset.activityId;
      const contract = state.payment.contracts.find(row => String(row.id) === String(activityId));
      if (event.target.checked && contract) {
        if (!Object.prototype.hasOwnProperty.call(state.payment.contractAmounts, activityId)) {
          state.payment.contractAmounts[activityId] = Math.max(0, Number(contract.remaining_amount) || 0);
        }
        const counterpart = els.contractActivityList.querySelector(
          `${event.target.matches(".up-contract-select") ? ".up-contract-early-select" : ".up-contract-select"}[data-activity-id="${CSS.escape(activityId)}"]`
        );
        if (counterpart) counterpart.checked = false;
        const amountButton = els.contractActivityList.querySelector(
          `[data-action="edit-contract-amount"][data-activity-id="${CSS.escape(activityId)}"]`
        );
        if (amountButton && amountButton.previousElementSibling) {
          amountButton.previousElementSibling.textContent = `Cash: ${money(state.payment.contractAmounts[activityId])}`;
          amountButton.textContent = "Edit amount";
        }
      }
      state.payment.confirmedContractOverpaymentFingerprint = null;
      adjustForContractCredit();
    });
    els.contractActivityList.addEventListener("click", event => {
      const button = event.target.closest('[data-action="edit-contract-amount"]');
      if (button) openContractAmountModal(button.dataset.activityId);
    });
    els.contractAmountOverlay.addEventListener("click", () => closeContractAmountModal());
    root.querySelectorAll('[data-action="close-contract-amount"]').forEach(button => {
      button.addEventListener("click", () => closeContractAmountModal());
    });
    root.querySelector('[data-action="save-contract-amount"]').addEventListener("click", saveContractAmount);
    els.contractAmountInput.addEventListener("input", updateContractAmountPreview);
    els.applyContractCredit.addEventListener("change", () => {
      adjustForContractCredit();
    });
    els.contractOverdraftAction.addEventListener("change", () => {
      renderContractPaymentCreditPreview();
      updateContractAmountPreview();
    });
    els.payrollOverdraftAction.addEventListener("change", renderPaymentTotals);
    [els.paymentPeriodStart, els.paymentPeriodEnd].forEach(input => {
      input.addEventListener("change", () => {
        refreshPaymentPreview().catch(err => showToast(err.message || "Unable to update payment period.", "error"));
      });
    });

    root.querySelector('[data-action="save-payroll-settings"]').addEventListener(
      "click", savePayrollSettings
    );
    root.querySelector('[data-action="open-payroll-settings"]').addEventListener(
      "click", openPayrollSettings
    );
    els.payrollSettingsOverlay.addEventListener("click", closePayrollSettings);
    root.querySelectorAll('[data-action="close-payroll-settings"]').forEach(button => {
      button.addEventListener("click", closePayrollSettings);
    });
    root.querySelectorAll("[data-payroll-tab]").forEach((tab, index, tabs) => {
      tab.addEventListener("click", () => activatePayrollRuleTab(tab.dataset.payrollTab));
      tab.addEventListener("keydown", event => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const nextIndex = event.key === "Home"
          ? 0
          : event.key === "End"
            ? tabs.length - 1
            : (index + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length;
        activatePayrollRuleTab(tabs[nextIndex].dataset.payrollTab, true);
      });
    });
    ["daily", "weekly", "hourly", "monthly"].forEach(frequency => {
      const mode = root.querySelector(`[data-absence-mode="${frequency}"]`);
      mode.addEventListener("change", () => updateAbsenceAmountState(frequency));
    });

    // -------------------------------------------------------------------
    // REVIEW
    // -------------------------------------------------------------------
    els.reviewOverlay.addEventListener(
      "click",
      closeReviewModal
    );

    root.querySelector(
      '[data-action="close-review"]'
    ).addEventListener(
      "click",
      closeReviewModal
    );

    root.querySelector(
      '[data-action="confirm-payment"]'
    ).addEventListener(
      "click",
      confirmPayment
    );

    // -------------------------------------------------------------------
    // DELETE CONFIRMATION
    // -------------------------------------------------------------------
    els.confirmOverlay.addEventListener(
      "click",
      closeDeleteConfirm
    );

    root.querySelector(
      '[data-action="cancel-confirm"]'
    ).addEventListener(
      "click",
      closeDeleteConfirm
    );

    root.querySelector(
      '[data-action="confirm-delete"]'
    ).addEventListener(
      "click",
      confirmDelete
    );

    // -------------------------------------------------------------------
    // ESCAPE
    // -------------------------------------------------------------------
    document.addEventListener(
      "keydown",
      e => {
        if (e.key !== "Escape") return;

        if (!els.contractAmountModal.hidden) {
          closeContractAmountModal();
        } else if (!els.contractWarningModal.hidden) {
          closeContractWarning();
        } else if (!els.confirmModal.hidden) {
          closeDeleteConfirm();
        } else if (!els.reviewModal.hidden) {
          closeReviewModal();
        } else if (!els.paymentModal.hidden) {
          closePaymentModal();
          returnFromPaymentHandoff();
        } else if (!els.attendanceModal.hidden) {
          closeAttendanceModal();
        } else if (!els.payrollSettingsModal.hidden) {
          closePayrollSettings();
        } else if (!els.formModal.hidden) {
          cancelPersonForm();
        } else if (!els.drawer.hidden) {
          closeDrawer();
        }
      }
    );

    // -------------------------------------------------------------------
    // CLOSE MORE MENU OUTSIDE CLICK
    // -------------------------------------------------------------------
    document.addEventListener(
      "click",
      e => {
        const menu =
          document.querySelector(
            ".up-more-menu"
          );

        const toggle =
          document.querySelector(
            '[data-action="toggle-more"]'
          );

        if (
          menu &&
          !menu.hidden &&
          !menu.contains(e.target) &&
          e.target !== toggle
        ) {
          menu.hidden = true;

          toggle?.setAttribute(
            "aria-expanded",
            "false"
          );
        }
      }
    );
  }

  // ---------------------------------------------------------------------
  // BOOTSTRAP
  // ---------------------------------------------------------------------
  async function loadPayrollSettings() {
    const settings = await apiGet("/payroll-settings");
    $("upPayrollWeekday").value = settings.payment_weekday;
    $("upWorkingDaysPerWeek").value = settings.working_days_per_week;
    $("upLateDeductionAmount").value = settings.late_deduction_amount;
    $("upUnmarkedDayResult").value = settings.unmarked_day_result;
    root.querySelectorAll("[data-standard-amount]").forEach(input => {
      input.value = Number(settings.standard_payment_amounts?.[input.dataset.standardAmount] || 0);
    });
    activatePayrollRuleTab("general");
    ["daily", "weekly", "hourly", "monthly"].forEach(frequency => {
      const rule = settings.frequency_rules[frequency];
      root.querySelector(`[data-absence-mode="${frequency}"]`).value = rule.mode;
      root.querySelector(`[data-absence-amount="${frequency}"]`).value = rule.amount;
      updateAbsenceAmountState(frequency);
    });
  }

  async function savePayrollSettings() {
    try {
      const frequencyRules = {};
      ["daily", "weekly", "hourly", "monthly"].forEach(frequency => {
        frequencyRules[frequency] = {
          mode: root.querySelector(`[data-absence-mode="${frequency}"]`).value,
          amount: Number(root.querySelector(`[data-absence-amount="${frequency}"]`).value || 0),
        };
      });
      const standardPaymentAmounts = {};
      root.querySelectorAll("[data-standard-amount]").forEach(input => {
        standardPaymentAmounts[input.dataset.standardAmount] = Number(input.value || 0);
      });
      await apiSend("/payroll-settings", "PUT", {
        payment_weekday: Number($("upPayrollWeekday").value),
        working_days_per_week: Number($("upWorkingDaysPerWeek").value),
        frequency_rules: frequencyRules,
        late_deduction_amount: Number($("upLateDeductionAmount").value || 0),
        unmarked_day_result: $("upUnmarkedDayResult").value,
        standard_payment_amounts: standardPaymentAmounts,
      });
      showToast("Payroll rules saved.", "success");
      closePayrollSettings();
    } catch (err) {
      showToast(err.message || "Unable to save payroll rules.", "error");
    }
  }

  wireEvents();

  (async function bootstrap() {
    setViewState("loading");

    try {
      await loadReferenceData();

      // A module page can open Employees with a module preselected (for
      // example Construction's Workers & People action). Keep the unit
      // filter empty so every unit in that module remains included.
      const initialModuleName = (root.dataset.initialModule || "").trim().toLowerCase();
      if (initialModuleName) {
        const initialModule = state.modules.find(module =>
          (module.name || "").trim().toLowerCase() === initialModuleName
        );
        if (initialModule) {
          els.filterModule.value = String(initialModule.id);
          state.filters.module_id = String(initialModule.id);
        }
      }

      await loadPayrollSettings();

      refreshUnitFilterOptions();
      refreshRoleFilterOptions();

      await loadPeople();
      if (root.dataset.userHandoff === "true") {
        openAddPersonForm();
      }
      let constructionHandoff = null;
      try {
        constructionHandoff = JSON.parse(
          window.sessionStorage.getItem("constructionPaymentHandoff") || "null"
        );
      } catch (error) {
        console.error("Unable to read construction payment handoff.", error);
        window.sessionStorage.removeItem("constructionPaymentHandoff");
      }
      if (constructionHandoff?.employee_id) {
        await openPaymentModal(
          Number(constructionHandoff.employee_id),
          constructionHandoff
        );
      }
      if (root.dataset.constructionAdd === "true") {
        if (!window.__constructionEmployeeAssignment) {
          try { window.__constructionEmployeeAssignment = JSON.parse(window.sessionStorage.getItem("constructionEmployeeAssignment") || "null"); }
          catch (error) { window.__constructionEmployeeAssignment = null; }
        }
        if (window.__constructionEmployeeAssignment) openAddPersonForm();
      }
    } catch (err) {
      console.error(err);
      setViewState("error");
    }
  })();
}



// If the existing UOMS dashboard loader looks for a page-init function by
// name (loadPage / initializePage), it should call initializeUsers()
// directly once users.html has been injected. Example wiring in the loader:
//
//   function loadPage(pageName) {
//       fetch(`/dashboard/${pageName}`)
//           .then(r => r.text())
//           .then(html => {
//               document.getElementById("pageContainer").innerHTML = html;
//               if (pageName === "users") {
//                   initializeUsers();
//               }
//           });
//   }
//
// No DOMContentLoaded listener is registered here on purpose — the page is
// injected dynamically and initializeUsers() is the sole entry point.

/**
 *#####################################reports####################################
*/
function initializeReports() {

    const root = document.querySelector(".uoms-reports");

    if (!root) {
        return;
    }

    const generator =
        root.querySelector("#uoms-report-generator");

    const reportModal =
        root.querySelector("#uoms-report-modal");

    const openGenerator =
        root.querySelector(
            '[data-report-action="open-generator"]'
        );

    const generateButton =
        root.querySelector(
            '[data-report-action="generate"]'
        );

    const recentReports = root.querySelector("#reportsRecentList");
    const reportTypeSelect = root.querySelector("#report-type");
    const reportScopeSelect = root.querySelector("#report-scope");
    const reportTitle = root.querySelector("#report-generator-title");
    const reportDescription = root.querySelector("#report-generator-description");
    let lastModalTrigger = null;
    let modalPositionFrame = null;
    let lockedMainContent = null;
    let previousMainContentOverflow = "";

    function syncReportModalBounds() {
        const content = document.getElementById("mainContent");
        if (!content || reportModal.hidden) return;
        const contentBounds = content.getBoundingClientRect();
        const topbar = document.querySelector(".topbar");
        const topbarBottom = topbar
            ? Math.max(0, topbar.getBoundingClientRect().bottom)
            : 0;
        const left = Math.max(0, contentBounds.left);
        const top = Math.max(0, contentBounds.top, topbarBottom);
        const right = Math.min(window.innerWidth, contentBounds.right);
        const bottom = Math.min(window.innerHeight, contentBounds.bottom);
        reportModal.style.left = `${left}px`;
        reportModal.style.top = `${top}px`;
        reportModal.style.width = `${Math.max(0, right - left)}px`;
        reportModal.style.height = `${Math.max(0, bottom - top)}px`;
    }

    function scheduleReportModalBounds() {
        if (modalPositionFrame !== null) return;
        modalPositionFrame = window.requestAnimationFrame(() => {
            modalPositionFrame = null;
            syncReportModalBounds();
        });
    }

    function openReportModal(options = {}) {
        if (options.type && reportTypeSelect) {
            reportTypeSelect.value = options.type;
        }
        if (options.scope && reportScopeSelect) {
            reportScopeSelect.value = options.scope;
        }
        if (reportTitle) {
            reportTitle.textContent = options.name ||
                reportTypeSelect?.selectedOptions[0]?.dataset.reportName ||
                "Create a report";
        }
        if (reportDescription) {
            reportDescription.textContent = options.description ||
                reportTypeSelect?.selectedOptions[0]?.dataset.reportDescription ||
                "Choose the report scope, time period and download format.";
        }
        lastModalTrigger = options.trigger || document.activeElement;
        lockedMainContent = document.getElementById("mainContent");
        if (lockedMainContent) {
            previousMainContentOverflow = lockedMainContent.style.overflow;
            lockedMainContent.style.overflow = "hidden";
            lockedMainContent.classList.add("reports-modal-open");
        }
        reportModal.hidden = false;
        reportModal.setAttribute("aria-hidden", "false");
        syncReportModalBounds();
        window.addEventListener("resize", scheduleReportModalBounds);
        window.addEventListener("scroll", scheduleReportModalBounds, true);
        generator.focus({ preventScroll: true });
    }

    function closeReportModal() {
        reportModal.hidden = true;
        reportModal.setAttribute("aria-hidden", "true");
        if (lockedMainContent) {
            lockedMainContent.style.overflow = previousMainContentOverflow;
            lockedMainContent.classList.remove("reports-modal-open");
            lockedMainContent = null;
        }
        window.removeEventListener("resize", scheduleReportModalBounds);
        window.removeEventListener("scroll", scheduleReportModalBounds, true);
        if (modalPositionFrame !== null) {
            window.cancelAnimationFrame(modalPositionFrame);
            modalPositionFrame = null;
        }
        if (lastModalTrigger && typeof lastModalTrigger.focus === "function") {
            lastModalTrigger.focus({ preventScroll: true });
        }
    }

    function handleReportModalKeydown(event) {
        if (event.key === "Escape") {
            closeReportModal();
            return;
        }
        if (event.key === "Tab") {
            const focusable = generator.querySelectorAll(
                'button:not([disabled]), select:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'
            );
            if (!focusable.length) {
                event.preventDefault();
                generator.focus();
                return;
            }
            const first = focusable[0];
            const last = focusable[focusable.length - 1];
            if (event.shiftKey && (
                document.activeElement === first ||
                document.activeElement === generator
            )) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && document.activeElement === generator) {
                event.preventDefault();
                first.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault();
                first.focus();
            }
        }
    }

    function escapeReportValue(value) {
        return String(value ?? "").replace(/[&<>"']/g, character => ({
            "&": "&amp;",
            "<": "&lt;",
            ">": "&gt;",
            '"': "&quot;",
            "'": "&#39;"
        })[character]);
    }

    function reportRow(report) {
        const downloadAction = root.dataset.canExport === "true"
            ? `<a class="report-action" href="${escapeReportValue(report.download_url)}" title="Download report" download><i class="fa-solid fa-download"></i></a>`
            : "";
        return `
            <tr>
                <td>
                    <div class="report-name">${escapeReportValue(report.name)}</div>
                    <div class="report-meta">${escapeReportValue(report.category)} · ${escapeReportValue(report.format)}</div>
                </td>
                <td>${escapeReportValue(report.scope)}</td>
                <td>${escapeReportValue(report.period)}</td>
                <td>${escapeReportValue(report.created)}</td>
                <td><span class="report-status"><i class="fa-solid fa-circle-check"></i> ${escapeReportValue(report.status)}</span></td>
                <td>${downloadAction}</td>
            </tr>`;
    }

    async function refreshSavedReports() {
        if (!recentReports) return;
        const response = await fetch("/dashboard/reports/data", {
            headers: { "Accept": "application/json" }
        });
        const data = await response.json();
        if (!response.ok || data.status !== "success") {
            throw new Error(data.message || "Unable to load saved reports.");
        }
        root.dataset.canExport = data.can_export ? "true" : "false";
        recentReports.innerHTML = (data.reports || []).map(reportRow).join("") ||
            '<tr><td colspan="6">No reports have been generated yet.</td></tr>';
    }

    refreshSavedReports().catch(error => {
        console.error("Saved reports error:", error);
        if (recentReports) {
            recentReports.innerHTML = '<tr><td colspan="6">Unable to load saved reports.</td></tr>';
        }
    });

    /* --------------------------------------------------
       OPEN GENERATOR
    -------------------------------------------------- */

    openGenerator?.addEventListener("click", event => {
        openReportModal({ trigger: event.currentTarget });
    });


    /* --------------------------------------------------
       CLOSE GENERATOR
    -------------------------------------------------- */

    root.querySelectorAll('[data-report-action="close-generator"]').forEach(button => {
        button.addEventListener("click", closeReportModal);
    });
    reportTypeSelect?.addEventListener("change", () => {
        const selected = reportTypeSelect.selectedOptions[0];
        if (reportTitle) {
            reportTitle.textContent = selected?.dataset.reportName || "Create a report";
        }
        if (reportDescription) {
            reportDescription.textContent = selected?.dataset.reportDescription ||
                "Choose the report scope, time period and download format.";
        }
    });
    reportModal?.addEventListener("click", event => {
        if (event.target === reportModal) closeReportModal();
    });
    reportModal?.addEventListener("wheel", event => {
        if (!generator.contains(event.target)) event.preventDefault();
    }, { passive: false });
    reportModal?.addEventListener("keydown", handleReportModalKeydown);


    /* --------------------------------------------------
       SELECT REPORT TYPE
    -------------------------------------------------- */

    root.querySelectorAll(
        "[data-report-type]"
    ).forEach(card => {

        card.addEventListener("click", () => {

            openReportModal({
                type: card.dataset.reportType,
                scope: card.dataset.reportScope,
                name: card.dataset.reportName,
                description: card.dataset.reportDescription,
                trigger: card
            });

        });

    });


    /* --------------------------------------------------
       GENERATE REPORT
    -------------------------------------------------- */

    generateButton?.addEventListener(
        "click",
        async () => {

            const reportType =
                root.querySelector("#report-type").value;

            const scope =
                root.querySelector("#report-scope").value;

            const period =
                root.querySelector("#report-period").value;

            const format =
                root.querySelector("#report-format").value;


            generateButton.disabled = true;

            const originalHTML =
                generateButton.innerHTML;

            generateButton.innerHTML = `
                <i class="fa-solid fa-spinner fa-spin"></i>
                Generating...
            `;


            try {

                const response = await fetch(
                    "/dashboard/reports/generate",
                    {
                        method: "POST",

                        headers: {
                            "Content-Type":
                                "application/json",

                            "X-Requested-With":
                                "XMLHttpRequest"
                        },

                        body: JSON.stringify({

                            report_type: reportType,
                            scope: scope,
                            period: period,
                            format: format

                        })
                    }
                );


                const data =
                    await response.json();


                if (!response.ok || data.status !== "success") {

                    throw new Error(
                        data.message ||
                        "Unable to generate report."
                    );

                }


                if (recentReports && data.report) {
                    if (data.can_export) root.dataset.canExport = "true";
                    recentReports.insertAdjacentHTML("afterbegin", reportRow(data.report));
                    const emptyRow = recentReports.querySelector('[colspan="6"]');
                    if (emptyRow) emptyRow.closest("tr").remove();
                }
                closeReportModal();


            } catch (error) {

                console.error(
                    "Report generation failed:",
                    error
                );

                alert(error.message || "Unable to generate the report.");

            } finally {

                generateButton.disabled = false;

                generateButton.innerHTML =
                    originalHTML;

            }

        }
    );


    /* --------------------------------------------------
       MODULE REPORTS
    -------------------------------------------------- */

    root.querySelectorAll(
        "[data-module-id]"
    ).forEach(link => {

        link.addEventListener("click", event => {

            event.preventDefault();

            const moduleId =
                link.dataset.moduleId;

            openReportModal({
                type: "module",
                scope: `module-${moduleId}`,
                name: `${link.closest(".reports-module-card")?.querySelector("h3")?.textContent.trim() || "Module"} overview`,
                description: "Review the operating units registered for this business domain.",
                trigger: link
            });

        });

    });

}
/*------------------------------------------------------
###################calender############################
-------------------------------------------------------- */
function initializeCalendar() {

    const root = document.querySelector(".uoms-calendar");

    if (!root) {
        console.warn("UOMS Calendar container not found.");
        return;
    }

    let currentDate = new Date();
    let currentView = "month";
    let currentScope = {
        type: "organization",
        id: null
    };

    let events = [];
    let scopeData = null;
    let editingEventId = null;
    let selectedCalendarEvent = null;
    let calendarModalState = null;
    const mainContentElement = document.getElementById("mainContent");
    const calendarModals = [
        root.querySelector("#calendar-event-modal"),
        root.querySelector("#calendar-event-details-modal")
    ];


    // -----------------------------------------------------
    // Helpers
    // -----------------------------------------------------

    function pad(value) {
        return String(value).padStart(2, "0");
    }


    function dateKey(date) {

        return (
            date.getFullYear() +
            "-" +
            pad(date.getMonth() + 1) +
            "-" +
            pad(date.getDate())
        );

    }


    function escapeHtml(value) {

        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#039;");

    }


    function formatDateTime(value) {

        const date = new Date(value);

        return date.toLocaleString(
            undefined,
            {
                dateStyle: "medium",
                timeStyle: "short"
            }
        );

    }

    function syncCalendarModalBounds(modal) {
        if (!mainContentElement || !modal) return;
        const content = mainContentElement.getBoundingClientRect();
        const topbar = document.querySelector(".topbar");
        const topbarBottom = topbar ? Math.max(0, topbar.getBoundingClientRect().bottom) : 0;
        const top = Math.max(0, content.top, topbarBottom);
        const left = Math.max(0, content.left);
        const right = Math.min(window.innerWidth, content.right);
        const bottom = Math.min(window.innerHeight, content.bottom);
        modal.style.inset = "auto";
        modal.style.left = `${left}px`;
        modal.style.top = `${top}px`;
        modal.style.width = `${Math.max(0, right - left)}px`;
        modal.style.height = `${Math.max(0, bottom - top)}px`;
    }

    function showCalendarModal(modal) {
        if (!modal) return;
        if (calendarModalState) closeCalendarModal(calendarModalState.modal);
        if (mainContentElement) {
            calendarModalState = {
                modal,
                content: mainContentElement,
                overflow: mainContentElement.style.overflow,
                overscrollBehavior: mainContentElement.style.overscrollBehavior,
                scrollTop: mainContentElement.scrollTop
            };
            mainContentElement.style.overflow = "hidden";
            mainContentElement.style.overscrollBehavior = "none";
            mainContentElement.classList.add("calendar-modal-open");
        }
        syncCalendarModalBounds(modal);
        modal.classList.add("open");
        modal.setAttribute("aria-hidden", "false");
        window.addEventListener("resize", resizeCalendarModal);
        window.addEventListener("scroll", resizeCalendarModal, true);
    }

    function resizeCalendarModal() {
        if (calendarModalState) syncCalendarModalBounds(calendarModalState.modal);
    }

    function closeCalendarModal(modal) {
        if (!modal) return;
        modal.classList.remove("open");
        modal.setAttribute("aria-hidden", "true");
        modal.style.removeProperty("inset");
        modal.style.removeProperty("left");
        modal.style.removeProperty("top");
        modal.style.removeProperty("width");
        modal.style.removeProperty("height");
        if (!calendarModalState || calendarModalState.modal !== modal) return;
        const state = calendarModalState;
        calendarModalState = null;
        state.content.classList.remove("calendar-modal-open");
        state.content.style.overflow = state.overflow;
        state.content.style.overscrollBehavior = state.overscrollBehavior;
        state.content.scrollTop = state.scrollTop;
        window.removeEventListener("resize", resizeCalendarModal);
        window.removeEventListener("scroll", resizeCalendarModal, true);
    }


    function monthLabel() {
        const label = root.querySelector("#calendar-month");
        if (currentView === "week") {
            const start = new Date(currentDate);
            start.setDate(start.getDate() - start.getDay());
            const end = new Date(start);
            end.setDate(end.getDate() + 6);
            label.textContent = `${start.toLocaleDateString(undefined, { month: "short", day: "numeric" })} – ${end.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" })}`;
            return;
        }

        label.textContent = currentDate.toLocaleDateString(
            undefined,
            {
                month: "long",
                year: "numeric"
            }
        );

    }


    // -----------------------------------------------------
    // Load hierarchy
    // -----------------------------------------------------

    async function loadScope() {

        const response = await fetch(
            "/dashboard/api/calendar/scope",
            {
                headers: {
                    "X-Requested-With": "XMLHttpRequest"
                }
            }
        );

        if (!response.ok) {
            throw new Error(
                "Unable to load calendar scope"
            );
        }

        scopeData = await response.json();
        if (!Array.isArray(scopeData.modules)) {
            throw new Error("Calendar scope data is invalid.");
        }
        root.querySelector("[data-calendar-create]").disabled = false;
        if (root.dataset.singleDomain === "true" && scopeData.modules.length) {
            currentScope = { type: "module", id: scopeData.modules[0].id };
        }

        renderScope();

    }


    function renderScope() {

        const container =
            document.getElementById(
                "calendar-module-scope"
            );

        container.innerHTML = "";

        scopeData.modules.forEach(
            module => {

                const group =
                    document.createElement("div");

                group.className =
                    "module-group";

                group.innerHTML = `

                    <button
                    type="button"
                    class="scope-option ${currentScope.type === "module" && String(currentScope.id) === String(module.id) ? "active" : ""}"
                    data-scope="module"
                    data-module-id="${module.id}"
                    onclick="
                            uomsCalendarToggleModule(
                                this,
                                ${module.id}
                            )
                        ">

                        <i class="fa-solid fa-layer-group"></i>
                        ${escapeHtml(module.name)}

                    </button>

                    <div class="unit-list">

                        ${module.units.map(unit => `

                            <button
                                type="button"
                                class="scope-option"
                                data-scope="unit"
                                data-module-id="${module.id}"
                                data-unit-id="${escapeHtml(unit.id)}"
                                onclick="
                                    uomsCalendarSetScope(
                                        'unit',
                                        '${escapeHtml(unit.id)}',
                                        ${module.id}
                                    )
                                ">

                                <i class="fa-solid fa-location-dot"></i>
                                ${escapeHtml(unit.name)}

                            </button>

                        `).join("")}

                    </div>

                `;

                container.appendChild(group);

            }
        );

    }


    window.uomsCalendarToggleModule =
        function(button, moduleId) {

            const group =
                button.closest(".module-group");

            group.classList.toggle("open");

            const scopeButton = group.querySelector(".scope-option");
            root.querySelectorAll(".scope-option").forEach(item => item.classList.remove("active"));
            scopeButton.classList.add("active");

            uomsCalendarSetScope(
                "module",
                moduleId
            );

        };


    // -----------------------------------------------------
    // Load events
    // -----------------------------------------------------

    async function loadEvents() {

        let params =
            new URLSearchParams();

        if (currentScope.type === "module" || currentScope.type === "unit") {

            params.set(
                "module_id",
                currentScope.type === "unit" ? currentScope.moduleId : currentScope.id
            );

        }

        if (currentScope.type === "unit") {

            params.set(
                "unit_id",
                currentScope.id
            );

        }
        const monthStart = currentView === "week"
            ? new Date(currentDate.getFullYear(), currentDate.getMonth(), currentDate.getDate() - currentDate.getDay())
            : new Date(currentDate.getFullYear(), currentDate.getMonth(), 1);
        const nextMonthStart = currentView === "week"
            ? new Date(monthStart.getFullYear(), monthStart.getMonth(), monthStart.getDate() + 7)
            : new Date(currentDate.getFullYear(), currentDate.getMonth() + 1, 1);
        params.set("start", toLocalInput(monthStart));
        params.set("end", toLocalInput(nextMonthStart));

        const response =
            await fetch(
                "/dashboard/api/calendar/events?" +
                params.toString(),
                {
                    headers: {
                        "X-Requested-With":
                            "XMLHttpRequest"
                    }
                }
            );

        if (!response.ok) {

            throw new Error(
                "Unable to load calendar events"
            );

        }

        const data =
            await response.json();

        events = data.events || [];

        renderCalendar();

    }

    function refreshVisibleCalendar() {
        loadEvents().catch(error => {
            console.error("Calendar load failed:", error);
            root.querySelector("#calendar-body").innerHTML =
                '<div class="calendar-empty">Unable to load calendar activities.</div>';
        });
    }


    // -----------------------------------------------------
    // Render calendar views
    // -----------------------------------------------------

    function renderCalendar() {
        monthLabel();
        const body = root.querySelector("#calendar-body");
        const dayHeaders = Array.from(root.querySelectorAll(".calendar-day-name"));
        body.innerHTML = "";
        if (currentView === "list") {
            root.querySelector(".calendar-days").hidden = true;
            body.classList.add("calendar-list");
            if (!events.length) {
                body.innerHTML = '<div class="calendar-empty">No activities scheduled for this period.</div>';
                return;
            }
            events.forEach(event => {
                const item = document.createElement("button");
                item.type = "button";
                item.className = "calendar-list-item";
                item.style.borderLeftColor = event.color || "#2563eb";
                item.innerHTML = `
                    <span class="calendar-list-date">${escapeHtml(formatDateTime(event.start))}</span>
                    <strong>${escapeHtml(event.title)}</strong>
                    <span>${escapeHtml(event.module)}${event.unit ? ` · ${escapeHtml(event.unit)}` : ""}</span>`;
                item.addEventListener("click", () => openEvent(event));
                body.appendChild(item);
            });
            return;
        }

        root.querySelector(".calendar-days").hidden = false;
        body.classList.remove("calendar-list");
        let visibleDates;
        if (currentView === "week") {
            const weekStart = new Date(currentDate);
            weekStart.setDate(weekStart.getDate() - weekStart.getDay());
            visibleDates = Array.from({ length: 7 }, (_, index) => {
                const date = new Date(weekStart);
                date.setDate(date.getDate() + index);
                return date;
            });
            dayHeaders.forEach((header, index) => {
                header.textContent = visibleDates[index].toLocaleDateString(undefined, {
                    weekday: "short",
                    day: "numeric"
                });
            });
        } else {
            const first = new Date(currentDate.getFullYear(), currentDate.getMonth(), 1);
            const last = new Date(currentDate.getFullYear(), currentDate.getMonth() + 1, 0);
            dayHeaders.forEach((header, index) => {
                header.textContent = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][index];
            });
            visibleDates = [
                ...Array(first.getDay()).fill(null),
                ...Array.from({ length: last.getDate() }, (_, index) =>
                    new Date(currentDate.getFullYear(), currentDate.getMonth(), index + 1)
                )
            ];
        }

        visibleDates.forEach(date => {
            const cell = document.createElement("div");
            cell.className = "calendar-cell";
            if (!date) {
                body.appendChild(cell);
                return;
            }
            if (dateKey(date) === dateKey(new Date())) cell.classList.add("today");
            cell.innerHTML = `<div class="calendar-number">${date.getDate()}</div>`;
            events.filter(event => dateKey(new Date(event.start)) === dateKey(date)).forEach(event => {
                const item = document.createElement("div");
                item.className = "calendar-event";
                item.style.borderLeftColor = event.color || "#2563eb";
                item.style.background = `${event.color || "#2563eb"}15`;
                item.innerHTML = `
                    <strong>${escapeHtml(event.title)}</strong>
                    <small>${new Date(event.start).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</small>`;
                item.addEventListener("click", eventClick => {
                    eventClick.stopPropagation();
                    openEvent(event);
                });
                cell.appendChild(item);
            });
            cell.addEventListener("click", () => openCreateForDate(date));
            body.appendChild(cell);
        });
    }


    // -----------------------------------------------------
    // Navigation
    // -----------------------------------------------------

    window.uomsCalendarPrevious =
        function() {

            if (currentView === "week") currentDate.setDate(currentDate.getDate() - 7);
            else currentDate.setMonth(currentDate.getMonth() - 1);
            refreshVisibleCalendar();

        };


    window.uomsCalendarNext =
        function() {

            if (currentView === "week") currentDate.setDate(currentDate.getDate() + 7);
            else currentDate.setMonth(currentDate.getMonth() + 1);
            refreshVisibleCalendar();

        };


    window.uomsCalendarToday =
        function() {

            currentDate = new Date();

            refreshVisibleCalendar();

        };


    window.uomsCalendarChangeView =
        function(view) {

            if (!["month", "week", "list"].includes(view)) return;
            currentView = view;
            root.querySelectorAll(".calendar-view button").forEach(button => {
                button.classList.toggle("active", button.dataset.view === view);
            });
            refreshVisibleCalendar();

        };


    // -----------------------------------------------------
    // Scope
    // -----------------------------------------------------

    window.uomsCalendarSetScope =
        function(type, id = null, moduleId = null) {

            currentScope = type === "unit"
                ? { type, id: String(id), moduleId: Number(moduleId) }
                : { type, id };

            root.querySelectorAll(".scope-option").forEach(el => el.classList.remove("active"));

            const activeScope = type === "organization"
                ? root.querySelector('[data-scope="organization"]')
                : type === "unit"
                    ? root.querySelector(`[data-scope="unit"][data-module-id="${moduleId}"][data-unit-id="${id}"]`)
                    : root.querySelector(`[data-scope="module"][data-module-id="${id}"]`);
            activeScope?.classList.add("active");

            loadEvents().catch(error => {
                console.error("Calendar scope change failed:", error);
                root.querySelector("#calendar-body").innerHTML =
                    '<div class="calendar-empty">Unable to load activities for this scope.</div>';
            });

        };


    // -----------------------------------------------------
    // Create modal
    // -----------------------------------------------------

    window.uomsCalendarOpenCreate =
        function() {

            openCreateForDate(
                new Date()
            );

        };


    function openCreateForDate(date) {
        if (!scopeData) return;

        document.getElementById(
            "calendar-modal-title"
        ).textContent =
            "Schedule activity";

        editingEventId = null;
        document.getElementById(
            "calendar-event-form"
        ).reset();


        const start =
            new Date(date);

        start.setHours(
            9,
            0,
            0,
            0
        );


        const end =
            new Date(start);

        end.setHours(
            10,
            0,
            0,
            0
        );


        document.getElementById(
            "calendar-event-start"
        ).value =
            toLocalInput(start);


        document.getElementById(
            "calendar-event-end"
        ).value =
            toLocalInput(end);


        const selectedModuleId = currentScope.type === "unit"
            ? currentScope.moduleId
            : currentScope.type === "module"
                ? currentScope.id
                : (root.dataset.singleDomain === "true" ? scopeData.modules[0]?.id : null);
        loadModuleOptions(selectedModuleId);
        document.getElementById("calendar-event-modal-save").textContent = "Save activity";
        showCalendarModal(root.querySelector("#calendar-event-modal"));

    }


    function toLocalInput(date) {

        return (
            date.getFullYear() +
            "-" +
            pad(date.getMonth() + 1) +
            "-" +
            pad(date.getDate()) +
            "T" +
            pad(date.getHours()) +
            ":" +
            pad(date.getMinutes())
        );

    }


    function loadModuleOptions(selectedModuleId = null, selectedUnitId = "") {

        const select =
            document.getElementById(
                "calendar-event-module"
            );

        const singleDomain = root.dataset.singleDomain === "true";
        select.innerHTML = singleDomain
            ? ""
            : '<option value="">Entire organization</option>';


        scopeData.modules.forEach(
            module => {

                select.innerHTML += `
                    <option value="${module.id}">
                        ${escapeHtml(
                            module.name
                        )}
                    </option>
                `;

            }
        );

        select.disabled = singleDomain;
        const moduleLabel = select.closest(".calendar-field");
        if (moduleLabel) moduleLabel.hidden = singleDomain;
        select.value = selectedModuleId == null ? "" : String(selectedModuleId);

        const unit = root.querySelector("#calendar-event-unit");
        const unitLabel = unit.closest(".calendar-field");
        function populateUnitOptions() {
            const module = scopeData.modules.find(item => String(item.id) === String(select.value));
            unit.innerHTML = '<option value="">Entire business area</option>';
            (module?.units || []).forEach(item => {
                unit.add(new Option(item.name, item.id));
            });
            unit.value = selectedUnitId ? String(selectedUnitId) : "";
            unit.disabled = !module || !module.units.length;
            if (unitLabel) unitLabel.hidden = !module || !module.units.length;
            updateCategoryOptions(module);
        }

        function updateCategoryOptions(module) {
            const categorySelect = root.querySelector("#calendar-event-category");
            const categories = {
                property: ["general", "inspection", "meeting", "maintenance", "payment"],
                construction: ["general", "inspection", "meeting", "maintenance", "payment"],
                retail: ["general", "meeting", "inventory", "payment"],
                farm: ["general", "meeting", "farm", "maintenance", "payment"]
            };
            const visible = module ? categories[module.domain] : null;
            Array.from(categorySelect.options).forEach(option => {
                option.hidden = Boolean(visible && !visible.includes(option.value));
            });
            if (visible && !visible.includes(categorySelect.value)) {
                categorySelect.value = "general";
            }
        }

        select.onchange =
            function() {
                selectedUnitId = "";
                populateUnitOptions();
            };
        populateUnitOptions();

    }


    // -----------------------------------------------------
    // Save event
    // -----------------------------------------------------

    window.uomsCalendarSaveEvent =
        async function() {

            const title =
                document.getElementById(
                    "calendar-event-title"
                ).value.trim();

            const start =
                document.getElementById(
                    "calendar-event-start"
                ).value;

            const end =
                document.getElementById(
                    "calendar-event-end"
                ).value;


            if (!title || !start || !end) {

                alert(
                    "Please complete the required fields."
                );

                return;

            }


            const moduleSelect =
                document.getElementById(
                    "calendar-event-module"
                );

            const unitSelect =
                document.getElementById(
                    "calendar-event-unit"
                );


            const moduleId =
                moduleSelect.value
                    ? Number(moduleSelect.value)
                    : null;

            const unitId = unitSelect.value || "";


            const module =
                scopeData.modules.find(
                    m =>
                        m.id === moduleId
                );


            const unit =
                module?.units.find(
                    u =>
                        String(u.id) === String(unitId)
                );


            const payload = {
                title,
                description: root.querySelector("#calendar-event-description").value,
                start,
                end,
                module_id: moduleId,
                unit_id: unitId,
                category: root.querySelector("#calendar-event-category").value
            };
            const saveButton = root.querySelector("#calendar-event-modal-save");
            saveButton.disabled = true;

            try {
                const url = editingEventId
                    ? `/dashboard/api/calendar/events/${encodeURIComponent(editingEventId)}`
                    : "/dashboard/api/calendar/events/create";
                const response = await fetch(url, {
                    method: editingEventId ? "PATCH" : "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-Requested-With": "XMLHttpRequest"
                    },
                    body: JSON.stringify(payload)
                });
                const data = await response.json();
                if (!response.ok) throw new Error(data.error || "Unable to save activity.");
                uomsCalendarCloseModal();
                await loadEvents();
                window.refreshCalendarNotifications?.();
            } catch(error) {
                console.error("Calendar save error:", error);
                alert(error.message || "Unable to save activity.");
            } finally {
                saveButton.disabled = false;
            }
        };

    root.querySelector("#calendar-event-form").addEventListener("submit", event => {
        event.preventDefault();
        window.uomsCalendarSaveEvent();
    });


    // -----------------------------------------------------
    // Open existing event
    // -----------------------------------------------------

    function openEvent(event) {
        selectedCalendarEvent = event;
        root.querySelector("#calendar-details-title").textContent = event.title;
        root.querySelector("#calendar-details-time").textContent =
            `${formatDateTime(event.start)} – ${formatDateTime(event.end)}`;
        root.querySelector("#calendar-details-scope").textContent =
            `${event.module || "Entire organization"}${event.unit ? ` · ${event.unit}` : ""} · ${event.category}`;
        root.querySelector("#calendar-details-description").textContent =
            event.description || "No additional details.";
        root.querySelector("#calendar-event-delete").hidden = !event.can_edit;
        root.querySelector("#calendar-details-edit").hidden = !event.can_edit;
        showCalendarModal(root.querySelector("#calendar-event-details-modal"));
    }

    window.uomsCalendarEditEvent = function() {
        const event = selectedCalendarEvent;
        if (!event?.can_edit) return;
        closeCalendarModal(root.querySelector("#calendar-event-details-modal"));
        editingEventId = event.id;
        root.querySelector("#calendar-modal-title").textContent = "Edit activity";
        root.querySelector("#calendar-event-title").value = event.title;
        root.querySelector("#calendar-event-start").value = toLocalInput(new Date(event.start));
        root.querySelector("#calendar-event-end").value = toLocalInput(new Date(event.end));
        root.querySelector("#calendar-event-description").value = event.description || "";
        root.querySelector("#calendar-event-category").value = event.category || "general";
        loadModuleOptions(event.module_id, event.unit_id);
        root.querySelector("#calendar-event-modal-save").textContent = "Save changes";
        showCalendarModal(root.querySelector("#calendar-event-modal"));
    };

    window.uomsCalendarDeleteEvent = async function() {
        const event = selectedCalendarEvent;
        if (!event?.can_edit || !window.confirm(`Delete "${event.title}"? This cannot be undone.`)) return;
        try {
            const response = await fetch(
                `/dashboard/api/calendar/events/${encodeURIComponent(event.id)}`,
                { method: "DELETE", headers: { "X-Requested-With": "XMLHttpRequest" } }
            );
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || "Unable to delete activity.");
            closeCalendarModal(root.querySelector("#calendar-event-details-modal"));
            await loadEvents();
            window.refreshCalendarNotifications?.();
        } catch (error) {
            console.error("Calendar delete error:", error);
            alert(error.message || "Unable to delete activity.");
        }
    };

    window.uomsCalendarShareEvent = function() {
        if (!selectedCalendarEvent) return;
        const event = selectedCalendarEvent;
        const message = [
            event.title,
            `${formatDateTime(event.start)} – ${formatDateTime(event.end)}`,
            `${event.module || "Entire organization"}${event.unit ? ` · ${event.unit}` : ""}`,
            event.description
        ].filter(Boolean).join("\n");
        window.open(`https://wa.me/?text=${encodeURIComponent(message)}`, "_blank", "noopener,noreferrer");
    };


    window.uomsCalendarCloseModal =
        function() {
            closeCalendarModal(root.querySelector("#calendar-event-modal"));
        };

    window.uomsCalendarCloseDetails = function() {
        closeCalendarModal(root.querySelector("#calendar-event-details-modal"));
    };

    // -----------------------------------------------------
    // Escape closes modal
    // -----------------------------------------------------

    root.addEventListener(
        "keydown",
        function(event) {
            if (event.key === "Escape") {
                if (root.querySelector("#calendar-event-details-modal").classList.contains("open")) {
                    uomsCalendarCloseDetails();
                } else {
                    uomsCalendarCloseModal();
                }
            }
        }
    );
    calendarModals.forEach(modal => {
        modal.addEventListener("click", event => {
            if (event.target === modal) closeCalendarModal(modal);
        });
    });


    // -----------------------------------------------------
    // Initialisation
    // -----------------------------------------------------

    (async function() {

        try {

            await loadScope();

            await loadEvents();

        } catch(error) {

            console.error(
                "Calendar initialization failed:",
                error
            );

            const body =
                document.getElementById(
                    "calendar-body"
                );

            body.innerHTML = `
                <div class="calendar-empty">
                    Unable to load calendar data.
                </div>
            `;

        }

    })();

}

/**
 * UOMS Finance dashboard
 * -----------------------
 * Presentation + interaction only. All aggregation, totals, and profit
 * math come from the Flask JSON endpoints -- this file never sums figures
 * itself, it only renders what the backend already computed.
 *
 * Entry point: initializeFinances(). The dashboard shell calls this after
 * injecting dashboard/partials/finances.html into the page, so this file
 * does NOT rely on DOMContentLoaded.
 */

function initializeFinance() {
    "use strict";
    // ========================================================
    // ELEMENTS
    // ========================================================
    const moduleSelect = document.getElementById("financeModuleSelect");
    const unitSelect = document.getElementById("financeUnitSelect");
    const typeFilter = document.getElementById("financeTypeFilter");
    const statusFilter = document.getElementById("financeStatusFilter");
    const transactionList = document.getElementById("financeTransactionList");
    const payrollFilterButton = document.getElementById("financePayrollBtn");
    const modal = document.getElementById("financeTransactionModal");
    const form = document.getElementById("financeTransactionForm");
    const formModule = document.getElementById("financeFormModule");
    const formUnit = document.getElementById("financeFormUnit");

    let modules = [];
    let currency = "KES";
    let managementScope = "single_domain";
    let payrollOnly = false;
    // ========================================================
    // FORMAT MONEY
    // ========================================================
    function money(value) {
        return new Intl.NumberFormat(
            "en-KE",
            {
                style: "currency",
                currency: currency,
                maximumFractionDigits: 0
            }
        ).format(value || 0);

    }

    // ========================================================
    // LOAD MODULES
    // ========================================================
    async function loadModules() {
        try {
            const response = await fetch("/api/finance/modules");
            if (!response.ok) {
                throw new Error("Unable to load modules");
            }

            const data = await response.json();
            modules = data.modules || [];
            currency = data.currency || "KES";
            managementScope = data.management_scope || "single_domain";

            moduleSelect.innerHTML = "";
            formModule.innerHTML = "";
            const allModulesOption = document.createElement("option");
            allModulesOption.value = "";
            allModulesOption.textContent = "Entire organization";
            if (managementScope !== "single_domain") moduleSelect.appendChild(allModulesOption);
            modules.forEach(module => {
                const filterOption = document.createElement("option");
                filterOption.value = module.id;
                filterOption.textContent = module.name;
                moduleSelect.appendChild(filterOption);

                const formOption = document.createElement("option");
                formOption.value = module.id;
                formOption.textContent = module.name;
                formModule.appendChild(formOption);
            });

            const singleDomainLabel = document.getElementById("financeSingleDomainLabel");
            const singleDomain = managementScope === "single_domain";
            moduleSelect.hidden = singleDomain;
            if (singleDomainLabel) {
                singleDomainLabel.textContent = modules[0] ? modules[0].name : "No business domain is enabled";
                singleDomainLabel.hidden = !singleDomain;
            }
            const formModuleLabel = formModule.closest("label");
            if (formModuleLabel) formModuleLabel.hidden = singleDomain;
            if (singleDomain && modules[0]) {
                moduleSelect.value = String(modules[0].id);
                formModule.value = String(modules[0].id);
            }
            populateUnits(moduleSelect.value, unitSelect);
            populateUnits(formModule.value, formUnit);

        } catch (error) {
            console.error("Finance modules error:", error);
            transactionList.innerHTML = '<div class="finance-empty">Unable to load available business domains.</div>';
            throw error;
        }
    }

    // ========================================================
    // POPULATE UNITS
    // ========================================================
    function populateUnits(moduleId, target) {
        target.innerHTML = "";
        const defaultOption = document.createElement("option");
        defaultOption.value = "";
        defaultOption.textContent = target === formUnit
            ? (moduleId ? "Select operating unit" : "Select business domain")
            : (moduleId ? "All operating units" : "All operating units");

        target.appendChild(defaultOption);
        if (!moduleId) {
            if (target === unitSelect) target.disabled = true;
            if (target === formUnit) {
                target.disabled = false;
                target.required = false;
            }
            return;
        }

        const module = modules.find(m => String(m.id) === String(moduleId));
        if (!module) {
            if (target === unitSelect) target.disabled = true;
            if (target === formUnit) {
                target.disabled = false;
                target.required = false;
            }
            return;
        }

        if (target === formUnit && !module.units.length) {
            defaultOption.textContent = "Organization-wide";
        }

        module.units.forEach(unit => {
            const option = document.createElement("option");
            option.value = unit.id;
            option.textContent = unit.name;

            target.appendChild(option);

        });
        if (target === unitSelect) target.disabled = !moduleId || !module.units.length;
        if (target === formUnit) {
            target.disabled = !module.units.length;
            target.required = module.units.length > 0;
        }

    }


    // ========================================================
    // LOAD SUMMARY
    // =======================================================
    async function loadSummary() {
        const params = new URLSearchParams();
        if (moduleSelect.value) {
            params.set("module_id", moduleSelect.value);
        }

        if (unitSelect.value) {
            params.set("unit_id", unitSelect.value);
        }


        try {
            const response = await fetch(`/api/finance/summary?${params}`);
            if (!response.ok) {
                throw new Error("Unable to load finance summary");
            }

            const data = await response.json();
            document.getElementById("financeSummaryError").hidden = true;
            document.getElementById("financeIncome").textContent = money(data.income);
            document.getElementById("financeExpenses").textContent = money(data.expenses);
            document.getElementById("financeBalance").textContent = money(data.balance);
            document.getElementById("financePending").textContent = money(data.pending_amount);
            document.getElementById("financePendingCount").textContent = `${data.pending_count} pending transaction${
                    data.pending_count === 1 ? "" : "s"
                }`;

        } catch (error) {
            console.error("Finance summary error:", error
            );
            const summaryError = document.getElementById("financeSummaryError");
            summaryError.textContent = "Unable to load the finance summary.";
            summaryError.hidden = false;
        }
    }

    // ========================================================
    // LOAD TRANSACTIONS
    // ========================================================
    async function loadTransactions() {
        transactionList.innerHTML = `
            <div class="finance-loading">
                Loading transactions...
            </div>
        `;


        const params = new URLSearchParams();
        if (moduleSelect.value) {
            params.set("module_id", moduleSelect.value);
        }

        if (unitSelect.value) {
            params.set("unit_id", unitSelect.value);
        }

        if (typeFilter.value) {
            params.set("type", typeFilter.value);
        }

        if (statusFilter.value) {
            params.set("status", statusFilter.value);
        }
        if (payrollOnly) {
            params.set("origin", "payroll");
        }


        try {
            const response = await fetch(`/api/finance/transactions?${params}`);
            if (!response.ok) {
                throw new Error("Unable to load transactions"
                );
            }

            const data = await response.json();
            renderTransactions(data.transactions || []);

        } catch (error) {
            console.error("Transactions error:", error);
            transactionList.innerHTML = `
                <div class="finance-empty">
                    Unable to load transactions.
                </div>
            `;

        }

    }


    // ========================================================
    // RENDER TRANSACTIONS
    // ========================================================

    function renderTransactions(transactions) {
        if (!transactions.length) {
            transactionList.innerHTML = `
                <div class="finance-empty">
                    No transactions found.
                </div>
            `;

            return;
        }

        transactionList.innerHTML = transactions.map(transaction => {
                const isIncome = transaction.type === "income";
                const amountClass = isIncome ? "money-in" : "money-out";
                const amountPrefix = isIncome ? "+" : "-";
                const statusClass = `status-${String(transaction.status || "").toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;

                return `
                    <div
                        class="transaction-row"
                        data-transaction-id="${escapeHtml(transaction.id)}"
                    >
                        <div>
                            <div class="transaction-title">
                                ${escapeHtml(
                                    transaction.description
                                )}
                            </div>
                            <div class="transaction-meta">${escapeHtml(transaction.origin)} · ${escapeHtml(transaction.category)}</div>
                            <div class="transaction-flow">${escapeHtml(transaction.source || "—")} → ${escapeHtml(transaction.destination || "—")}</div>
                            <div class="transaction-meta">${escapeHtml(transaction.date || "")}${transaction.method ? ` · ${escapeHtml(transaction.method)}` : ""}</div>
                        </div>

                        <div>
                            <div class="transaction-meta">
                                Module
                            </div>
                            <strong>
                                ${escapeHtml(
                                    transaction.module_name
                                )}
                            </strong>
                        </div>

                        <div>

                            <div class="transaction-meta">
                                Unit
                            </div>
                            <strong>
                                ${escapeHtml(
                                    transaction.unit_name
                                )}
                            </strong>
                        </div>

                        <div>
                            <div class="transaction-meta">
                                Amount
                            </div>
                            <strong
                                class="transaction-amount ${amountClass}"
                            >
                                ${amountPrefix}
                                ${money(transaction.amount)}
                            </strong>
                        </div>

                        <div>
                            <span
                                class="transaction-status ${statusClass}"
                            >
                                ${escapeHtml(
                                    transaction.status
                                )}
                            </span>

                            ${
                                transaction.approvable && transaction.approval_id
                                ?
                                `
                                    <button
                                        class="transaction-approve"
                                        data-approve-id="${escapeHtml(transaction.approval_id)}"
                                    >
                                        Approve
                                    </button>
                                `
                                :
                                ""
                            }

                        </div>

                    </div>

                `;

            }).join("");

    }


    // ========================================================
    // ESCAPE HTML
    // ========================================================

    function escapeHtml(value) {

        const div =
            document.createElement("div");

        div.textContent =
            value ?? "";

        return div.innerHTML;

    }


    // ========================================================
    // REFRESH
    // ========================================================

    async function refreshFinance() {

        await Promise.all([
            loadSummary(),
            loadTransactions()
        ]);

    }


    // ========================================================
    // MODAL
    // ========================================================

    function openModal() {

        modal.hidden = false;

    }


    function closeModal() {

        modal.hidden = true;

        form.reset();

        populateUnits(formModule.value, formUnit);

        populateUnits(
            moduleSelect.value,
            unitSelect
        );

    }


    document.getElementById(
        "financeAddTransactionBtn"
    )?.addEventListener(
        "click",
        openModal
    );


    document.getElementById(
        "financeCloseModal"
    )?.addEventListener(
        "click",
        closeModal
    );


    document.getElementById(
        "financeCancelTransaction"
    )?.addEventListener(
        "click",
        closeModal
    );


    // ========================================================
    // FORM MODULE → UNIT
    // ========================================================

    formModule?.addEventListener(
        "change",
        function () {

            populateUnits(
                this.value,
                formUnit
            );

        }
    );


    // ========================================================
    // CREATE TRANSACTION
    // ========================================================

    form?.addEventListener(
        "submit",
        async function (event) {

            event.preventDefault();


            const formData =
                new FormData(form);


            const payload = {

                type:
                    formData.get("type"),

                category:
                    formData.get("category"),

                description:
                    formData.get("description"),

                amount:
                    formData.get("amount"),

                module_id:
                    formData.get("module_id"),

                unit_id:
                    formData.get("unit_id"),

                source:
                    formData.get("source"),

                destination:
                    formData.get("destination"),

                date:
                    formData.get("date"),

                method:
                    formData.get("method")

            };


            try {

                const response =
                    await fetch(
                        "/api/finance/transactions",
                        {
                            method: "POST",

                            headers: {
                                "Content-Type":
                                    "application/json",

                                "X-Requested-With":
                                    "XMLHttpRequest"
                            },

                            body:
                                JSON.stringify(payload)
                        }
                    );


                const data =
                    await response.json();


                if (!response.ok) {

                    throw new Error(
                        data.error ||
                        "Unable to save transaction"
                    );

                }


                closeModal();

                await refreshFinance();


            } catch (error) {

                console.error(
                    "Create transaction error:",
                    error
                );

                alert(
                    error.message
                );

            }

        }
    );


    // ========================================================
    // APPROVE TRANSACTION
    // ========================================================

    transactionList?.addEventListener(
        "click",
        async function (event) {

            const button =
                event.target.closest(
                    "[data-approve-id]"
                );


            if (!button) {
                return;
            }


            const id =
                button.dataset.approveId;


            try {

                const response =
                    await fetch(
                        `/api/finance/transactions/${id}/approve`,
                        {
                            method: "POST",

                            headers: {
                                "X-Requested-With":
                                    "XMLHttpRequest"
                            }
                        }
                    );


                const data =
                    await response.json();


                if (!response.ok) {

                    throw new Error(
                        data.error ||
                        "Unable to approve transaction"
                    );

                }


                await refreshFinance();


            } catch (error) {

                console.error(
                    "Approval error:",
                    error
                );

                alert(
                    error.message
                );

            }

        }
    );


    // ========================================================
    // SCOPE CHANGE
    // ========================================================

    moduleSelect?.addEventListener(
        "change",
        async function () {

            populateUnits(
                this.value,
                unitSelect
            );

            await refreshFinance();

        }
    );


    unitSelect?.addEventListener(
        "change",
        refreshFinance
    );


    typeFilter?.addEventListener(
        "change",
        function () {
            payrollOnly = false;
            updatePayrollFilterButton();
            loadTransactions();
        }
    );


    statusFilter?.addEventListener(
        "change",
        function () {
            payrollOnly = false;
            updatePayrollFilterButton();
            loadTransactions();
        }
    );

    function updatePayrollFilterButton() {
        payrollFilterButton?.classList.toggle("is-active", payrollOnly);
        payrollFilterButton?.setAttribute("aria-pressed", String(payrollOnly));
    }


    // ========================================================
    // QUICK FILTERS
    // ========================================================

    document
        .querySelectorAll(
            "[data-finance-filter]"
        )
        .forEach(button => {

            button.addEventListener(
                "click",
                function () {

                    const filter =
                        this.dataset.financeFilter;

                    payrollOnly = false;
                    updatePayrollFilterButton();

                    if (
                        filter === "Pending"
                    ) {

                        statusFilter.value =
                            "Pending";

                        typeFilter.value = "";

                    } else {

                        typeFilter.value =
                            filter;

                        statusFilter.value = "";

                    }


                    loadTransactions();

                }
            );

        });


    // ========================================================
    // EMPLOYEE PAYMENTS FILTER
    // ========================================================

    payrollFilterButton?.addEventListener(
        "click",
        function () {
            payrollOnly = !payrollOnly;
            typeFilter.value = payrollOnly ? "expense" : "";
            statusFilter.value = "";
            updatePayrollFilterButton();
            loadTransactions();
        }
    );


    // ========================================================
    // INITIALIZE
    // ========================================================

    loadModules()
        .then(refreshFinance)
        .catch(error => console.error("Finance initialization error:", error));

}

// ---------------------------------------------------------------------------
// small presentation utilities
// ---------------------------------------------------------------------------

function formatMoney(amount, currency) {
    if (amount === null || amount === undefined || Number.isNaN(amount)) return '\u2014';
    const value = Number(amount);
    const formatted = Math.abs(value).toLocaleString('en-KE', { maximumFractionDigits: 0 });
    return `${currency || 'KES'} ${formatted}`;
}

function formatDate(isoDate) {
    try {
        const d = new Date(isoDate + 'T00:00:00');
        return d.toLocaleDateString('en-KE', { day: '2-digit', month: 'short' });
    } catch (e) {
        return isoDate;
    }
}

function labelize(key) {
    return key.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
}

function escapeHTML(str) {
    const div = document.createElement('div');
    div.textContent = str == null ? '' : String(str);
    return div.innerHTML;
}

function debounce(fn, wait) {
    let t;
    return (...args) => {
        clearTimeout(t);
        t = setTimeout(() => fn(...args), wait);
    };
}


/* =========================================
   CENTRAL ANALYTICS SUBSYSTEM
========================================= */
function initializeAnalytics() {
    if (window.UOMSAnalytics) window.UOMSAnalytics.initialize();
}


/* =========================================
   MODULES OVERVIEW INITIALIZATION
========================================= */

function initializeModulesOverview() {
    (function(){
  'use strict';
  var exp = {};

  /* ── Module toggle ── */
  window.uomsToggle = function(id) {
    var p = document.getElementById('up-'+id);
    var i = document.getElementById('ebi-'+id);
    if (!p) return;
    if (exp[id]) {
      exp[id] = false;
      p.classList.remove('open');
      if (i) i.style.transform = '';
    } else {
      exp[id] = true;
      p.classList.add('open');
      if (i) i.style.transform = 'rotate(180deg)';
    }
  };

  window.uomsExpandAll = function() {
    document.querySelectorAll('.up').forEach(function(p) {
      p.classList.add('open');
      var id = p.id.replace('up-','');
      exp[id] = true;
      var i = document.getElementById('ebi-'+id);
      if (i) i.style.transform = 'rotate(180deg)';
    });
  };

  window.uomsCollapseAll = function() {
    document.querySelectorAll('.up').forEach(function(p) {
      p.classList.remove('open');
      var id = p.id.replace('up-','');
      exp[id] = false;
      var i = document.getElementById('ebi-'+id);
      if (i) i.style.transform = '';
    });
  };

  /* ── Workspace navigation ── */
  window.uomsOpenWorkspace = function(branchId) {
    /* Replace with actual navigation: window.location.href = '/workspace/' + branchId */
    console.log('Open workspace:', branchId);
  };

  /* ── Global search ── */
  window.uomsSearch = function(q) {
    var v = q.toLowerCase().trim();
    document.querySelectorAll('.mc').forEach(function(mc) {
      if (!v) { mc.style.display = ''; return; }
      var name = (mc.querySelector('.mnm') || {}).textContent || '';
      var desc = (mc.querySelector('.mdsc') || {}).textContent || '';
      var units = mc.querySelectorAll('.unm, .uloc, .umgr');
      var unitText = Array.from(units).map(function(el){return el.textContent;}).join(' ').toLowerCase();
      if (name.toLowerCase().includes(v) || desc.toLowerCase().includes(v) || unitText.includes(v)) {
        mc.style.display = '';
        var id = mc.id.replace('mc-','');
        exp[id] = true;
        var p = document.getElementById('up-'+id);
        var i = document.getElementById('ebi-'+id);
        if (p) p.classList.add('open');
        if (i) i.style.transform = 'rotate(180deg)';
      } else {
        mc.style.display = 'none';
      }
    });
  };

  /* ── Employee modal ── */
  var _curEmps = [];

  window.uomsOpenEmp = function(moduleId, branchId) {
    var store = document.getElementById('emp-store-'+branchId);
    if (!store) return;
    var branchName = store.dataset.branch;
    var entries = store.querySelectorAll('.emp-entry');
    _curEmps = Array.from(entries).map(function(el) {
      return {
        name: el.dataset.name, role: el.dataset.role,
        dept: el.dataset.dept, c: el.dataset.color, tc: el.dataset.textColor
      };
    });
    document.getElementById('emp-modal-title').innerHTML =
      '<i class="fa fa-users" style="color:var(--blue)"></i>' + branchName + ' — Staff (' + _curEmps.length + ')';
    uomsRenderEmps(_curEmps);
    document.getElementById('uoms-emp-modal').classList.add('open');
  };

  window.uomsFilterEmps = function(q) {
    var v = q.toLowerCase();
    uomsRenderEmps(q ? _curEmps.filter(function(e){
      return e.name.toLowerCase().includes(v) || e.role.toLowerCase().includes(v) || e.dept.toLowerCase().includes(v);
    }) : _curEmps);
  };

  window.uomsActFilter = function(el) {
    document.querySelectorAll('#emp-filters .btn').forEach(function(b){b.style.background='';b.style.color='';});
    el.style.background = '#f1f5f9'; el.style.color = 'var(--blue)';
  };

  function uomsRenderEmps(list) {
    var body = document.getElementById('emp-modal-body');
    if (!list.length) {
      body.innerHTML = '<div style="text-align:center;padding:2rem;color:var(--muted);font-size:12px"><i class="fa fa-user-slash" style="font-size:24px;display:block;margin-bottom:8px;color:var(--light)"></i>No employees found</div>';
      return;
    }
    body.innerHTML = list.map(function(e) {
      var ini = e.name.split(' ').map(function(w){return w[0];}).join('').substring(0,2).toUpperCase();
      return '<div class="emp-item"><div class="emp-av" style="background:'+e.c+';color:'+e.tc+'">'+ini+'</div>'+
             '<div style="flex:1"><div class="emp-name">'+e.name+'</div><div class="emp-role">'+e.role+'</div></div>'+
             '<span class="emp-dept" style="background:'+e.c+';color:'+e.tc+'">'+e.dept+'</span></div>';
    }).join('');
  }

  /* ── Payment modal ── */
  window.uomsOpenPay = function(moduleId, branchId) {
    var store = document.getElementById('pay-store-'+branchId);
    if (!store) return;
    var branchName = store.dataset.branch;
    var entries = store.querySelectorAll('.pay-entry');
    document.getElementById('pay-modal-title').innerHTML =
      '<i class="fa fa-credit-card" style="color:var(--blue)"></i>' + branchName + ' — Payments';
    var methods = Array.from(entries).map(function(el){
      return '<div class="pay-item">'+
        '<div class="pay-icon" style="background:'+el.dataset.bg+';color:'+el.dataset.color+'"><i class="fa '+el.dataset.icon+'"></i></div>'+
        '<div style="flex:1"><div style="font-size:12px;font-weight:600">'+el.dataset.name+'</div><div style="font-size:11px;color:var(--muted)">'+el.dataset.desc+'</div></div>'+
        (el.dataset.default==='1'?'<span class="pay-def">Default</span>':'')+
        '</div>';
    }).join('');
    document.getElementById('pay-modal-body').innerHTML =
      '<div style="font-size:11px;font-weight:600;color:var(--muted);text-transform:uppercase;letter-spacing:.07em;margin-bottom:8px">'+entries.length+' method'+(entries.length!==1?'s':'')+' configured</div>'+
      methods+
      '<div style="border-top:0.5px solid var(--border);padding-top:10px;margin-top:8px">'+
      '<div style="font-size:11px;font-weight:600;color:var(--muted);text-transform:uppercase;letter-spacing:.07em;margin-bottom:8px">Quick actions</div>'+
      '<div style="display:flex;gap:6px;flex-wrap:wrap">'+
      '<button class="btn"><i class="fa fa-file-invoice-dollar"></i>Payroll</button>'+
      '<button class="btn"><i class="fa fa-arrow-circle-down"></i>Collections</button>'+
      '<button class="btn"><i class="fa fa-arrow-circle-up"></i>Disbursements</button>'+
      '<button class="btn"><i class="fa fa-mobile-alt"></i>M-Pesa</button></div></div>';
    document.getElementById('uoms-pay-modal').classList.add('open');
  };

  /* ── Modal close ── */
  window.uomsCloseModal = function(type) {
    document.getElementById('uoms-'+type+'-modal').classList.remove('open');
  };
  document.addEventListener('keydown', function(e){
    if (e.key === 'Escape') {
      document.querySelectorAll('.emp-modal-overlay.open,.pay-modal-overlay.open').forEach(function(m){m.classList.remove('open');});
    }
  });

  /* ── Ripple effect ── */
  document.querySelector('.uoms-overview').addEventListener('click', function(e) {
    var r = e.target.closest('.rp');
    if (!r) return;
    var rp = document.createElement('span'); rp.className = 'rpl';
    var rc = r.getBoundingClientRect();
    var sz = Math.max(rc.width, rc.height) * 1.5;
    rp.style.cssText = 'width:'+sz+'px;height:'+sz+'px;left:'+(e.clientX-rc.left-sz/2)+'px;top:'+(e.clientY-rc.top-sz/2)+'px';
    r.appendChild(rp); setTimeout(function(){rp.remove();}, 500);
  });
})();
}

/*#######################################################################
#########################################################################*/

/* =========================================
   VIEW MODULE DETAILS
========================================= */

function viewModuleDetails(moduleId){

    if(!moduleId){
        return;
    }

    /*
    Later this can load a detailed
    module page into your mainContent.

    Example:

    loadPage(
        `/dashboard/modules/${moduleId}`,
        null
    );

    */

    console.log(
        "Viewing module:",
        moduleId
    );

}


async function initializeWorkspaceModules() {
    const root = document.getElementById("workspaceModulesPage");
    if (!root || root.dataset.initialized === "true") return;
    root.dataset.initialized = "true";

    const feedback = document.getElementById("workspaceModulesFeedback");
    const monthlyPrice = Number(root.dataset.moduleMonthlyPrice) || 0;

    function showFeedback(message, isError = false) {
        if (!feedback) return;
        feedback.textContent = message;
        feedback.dataset.error = isError ? "true" : "false";
        feedback.hidden = false;
    }

    root.querySelectorAll("[data-module-action]").forEach(button => {
        button.addEventListener("click", async () => {
            const action = button.dataset.moduleAction;
            const moduleName = button.dataset.moduleName;
            const moduleId = button.dataset.moduleId;
            let confirmation = "";
            if (action === "add") {
                confirmation = `Add ${moduleName} to the workspace? It adds KSh ${monthlyPrice.toLocaleString()} per month to future plan pricing.`;
            } else if (action === "unsuspend") {
                confirmation = `Unsuspend ${moduleName}? Its existing enrollment and records will be retained.`;
            } else if (action === "suspend") {
                confirmation = `Suspend ${moduleName}? Its access will stop, but its enrollment and records will be preserved.`;
            }
            if (action === "delete") {
                const typedName = window.prompt(
                    `Type "${moduleName}" to permanently remove it and delete its workspace records. This cannot be undone:`
                );
                if (typedName !== moduleName) return;
            } else if (!window.confirm(confirmation)) {
                return;
            }

            if (feedback && feedback.dataset.error === "true") {
                feedback.hidden = true;
                feedback.dataset.error = "false";
            }
            button.disabled = true;
            const previousText = button.textContent;
            button.textContent = "Applying…";
            try {
                const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content;
                const response = await fetch(`/dashboard/modules/api/${encodeURIComponent(moduleId)}`, {
                    method: "POST",
                    credentials: "same-origin",
                    headers: Object.assign(
                        { "Content-Type": "application/json", Accept: "application/json" },
                        csrfToken ? { "X-CSRFToken": csrfToken } : {}
                    ),
                    body: JSON.stringify({
                        action,
                        confirm_module_name: action === "delete" ? moduleName : undefined
                    })
                });
                const result = await response.json();
                if (!response.ok || result.status !== "success") {
                    throw new Error(result.message || "Unable to update this module.");
                }

                const mainContent = document.getElementById("mainContent");
                const scopeChanged = mainContent?.dataset.managementScope &&
                    mainContent.dataset.managementScope !== result.data.management_scope;
                if (scopeChanged) {
                    window.location.assign("/dashboard");
                    return;
                }

                showFeedback(result.message);
                if (typeof refreshSettingsSubview === "function") {
                    await refreshSettingsSubview("modules");
                } else if (typeof window.loadPage === "function") {
                    await window.loadPage("/dashboard/modules/manage", null, "modules");
                }
            } catch (error) {
                showFeedback(error.message || "Unable to update this module.", true);
                button.disabled = false;
                button.textContent = previousText;
            }
        });
    });
}

/* =================================================
   UOMS SETTINGS
================================================= */

function initializeSettings() {

    const settingsRoot = document.querySelector(".settings_page");
    if (!settingsRoot || settingsRoot.dataset.initialized === "true") return;
    settingsRoot.dataset.initialized = "true";

    /* ============================================
       SETTINGS NAVIGATION
    ============================================ */

    const navItems = settingsRoot.querySelectorAll(".settings_nav_item");


    navItems.forEach(nav => {

        nav.addEventListener("click", () => {

            const target =
                nav.dataset.settings;

            if (target === "modules" || target === "billing") {
                openSettingsSubview(target);
                return;
            }

            showSettingsPanel(target);

        });

    });


    /* ============================================
       THEME
    ============================================ */

    const themeOptions =
        document.querySelectorAll(
            ".theme_option"
        );


    themeOptions.forEach(option => {

        option.addEventListener(
            "click",
            function() {

                themeOptions.forEach(item => {

                    item.classList.remove(
                        "active"
                    );

                });


                this.classList.add(
                    "active"
                );


                const theme =
                    this.dataset.theme;


                localStorage.setItem(
                    "uoms_theme",
                    theme
                );


                applyTheme(theme);

            }
        );

    });


    function applyTheme(theme) {

        if (theme === "dark") {

            document.body.classList.add(
                "dark_mode"
            );

        }

        else if (theme === "light") {

            document.body.classList.remove(
                "dark_mode"
            );

        }

        else {

            const prefersDark =
                window.matchMedia(
                    "(prefers-color-scheme: dark)"
                ).matches;


            document.body.classList.toggle(
                "dark_mode",
                prefersDark
            );

        }

    }


    /* ============================================
       SAVE SETTINGS
    ============================================ */

    const api = "/dashboard/settings/api";
    const saveButton = document.getElementById("saveSettings");
    const dashboardViewSelect = document.getElementById("dashboardView");
    const singleModuleGroup = document.getElementById("singleDomainModuleGroup");
    const singleModuleSelect = document.getElementById("singleDomainModule");
    const confirmSingleDomain = document.getElementById("confirmSingleDomain");
    const rememberMe = document.getElementById("rememberMe");
    const notificationInputs = {
        email: document.getElementById("notificationEmail"),
        system_alerts: document.getElementById("notificationSystemAlerts"),
        push: document.getElementById("notificationPush")
    };

    function updateSingleDomainControls() {
        if (singleModuleGroup && dashboardViewSelect) {
            singleModuleGroup.hidden = dashboardViewSelect.value !== "single_domain";
        }
    }

    if (dashboardViewSelect) {
        dashboardViewSelect.addEventListener("change", updateSingleDomainControls);
        updateSingleDomainControls();
    }

    function settingsRequest(url, method, data) {
        return fetch(url, {
            method: method,
            headers: { "Content-Type": "application/json" },
            body: data ? JSON.stringify(data) : undefined
        }).then(response => response.json().then(result => {
            if (!response.ok || result.status !== "success") {
                throw new Error(result.message || "Unable to update settings.");
            }
            return result;
        }));
    }

    function showSettingsMessage(message) {
        window.alert(message);
    }

    const deleteOrganizationButton = settingsRoot.querySelector("#openDeleteOrganization");
    const deleteOrganizationDialog = settingsRoot.querySelector("#deleteOrganizationDialog");
    const deleteOrganizationForm = settingsRoot.querySelector("#deleteOrganizationForm");
    const deleteOrganizationFeedback = settingsRoot.querySelector("#deleteOrganizationFeedback");
    if (deleteOrganizationButton && deleteOrganizationDialog && deleteOrganizationForm) {
        deleteOrganizationButton.addEventListener("click", () => {
            deleteOrganizationFeedback.hidden = true;
            deleteOrganizationForm.reset();
            deleteOrganizationDialog.showModal();
        });

        deleteOrganizationDialog.querySelectorAll("[data-close-delete-organization]").forEach(button => {
            button.addEventListener("click", () => deleteOrganizationDialog.close());
        });
        deleteOrganizationDialog.addEventListener("click", event => {
            if (event.target === deleteOrganizationDialog) deleteOrganizationDialog.close();
        });
        deleteOrganizationForm.addEventListener("submit", async event => {
            event.preventDefault();
            const submitButton = deleteOrganizationForm.querySelector("#confirmDeleteOrganization");
            const originalText = submitButton.textContent;
            submitButton.disabled = true;
            submitButton.textContent = "Deleting...";
            deleteOrganizationFeedback.hidden = true;
            try {
                const result = await settingsRequest(
                    "/dashboard/settings/organization/delete",
                    "POST",
                    {
                        organization_name: deleteOrganizationForm.elements.organization_name.value.trim(),
                        current_password: deleteOrganizationForm.elements.current_password.value
                    }
                );
                window.location.assign(result.redirect_url || "/");
            } catch (error) {
                deleteOrganizationFeedback.textContent = error.message || "Organization deletion failed.";
                deleteOrganizationFeedback.hidden = false;
                deleteOrganizationForm.elements.current_password.value = "";
            } finally {
                submitButton.disabled = false;
                submitButton.textContent = originalText;
            }
        });
    }

    function loadSettings() {
        settingsRequest(api, "GET")
            .then(data => {
                data = data.data;
                if (rememberMe) rememberMe.checked = data.remember_me;
                Object.keys(notificationInputs).forEach(key => {
                    if (notificationInputs[key]) {
                        notificationInputs[key].checked = Boolean(data.notification_preferences[key]);
                    }
                });
                if (dashboardViewSelect) {
                    dashboardViewSelect.value = data.dashboard_view;
                }
                updateSingleDomainControls();

                if (singleModuleSelect && data.modules.length) {
                    singleModuleSelect.innerHTML = "";
                    data.modules.forEach(module => {
                        const option = document.createElement("option");
                        option.value = module.id;
                        option.textContent = module.name;
                        singleModuleSelect.appendChild(option);
                    });
                }
                if (singleModuleSelect && data.dashboard_module_id != null) {
                    singleModuleSelect.value = String(data.dashboard_module_id);
                } else if (singleModuleSelect && data.modules.length) {
                    singleModuleSelect.value = String(data.modules[0].id);
                }
                if (data.two_factor_enabled) {
                    const button = document.getElementById("configureTwoFactor");
                    if (button) button.textContent = "Disable";
                }
                if (data.is_initial_workspace_owner && data.notification_preferences.system_alerts) {
                    settingsRequest("/dashboard/settings/api/notifications", "GET")
                        .then(result => result.data.forEach(event => {
                            console.info("[UOMS workspace notification]", event);
                        }))
                        .catch(error => console.error("Unable to load workspace notifications:", error));
                }
            })
            .catch(error => showSettingsMessage(error.message));
    }

    loadSettings();

    if (saveButton) {
        saveButton.addEventListener("click", async function() {
            const original = this.innerHTML;
            this.disabled = true;
            this.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Saving...';
            try {
                const payload = {
                    notification_preferences: {
                        email: Boolean(notificationInputs.email && notificationInputs.email.checked),
                        system_alerts: Boolean(notificationInputs.system_alerts && notificationInputs.system_alerts.checked),
                        push: Boolean(notificationInputs.push && notificationInputs.push.checked)
                    }
                };
                if (rememberMe) payload.remember_me = Boolean(rememberMe.checked);

                if (dashboardViewSelect && !dashboardViewSelect.disabled) {
                    const organization = {};
                    [
                        ["name", "organizationName"],
                        ["business_type", "organizationBusinessType"]
                    ].forEach(([key, id]) => {
                        const input = document.getElementById(id);
                        if (input) organization[key] = input.value.trim();
                    });
                    payload.organization = organization;
                    payload.dashboard_view = dashboardViewSelect.value;
                    if (dashboardViewSelect.value === "single_domain") {
                        payload.dashboard_module_id = singleModuleSelect && singleModuleSelect.value;
                        payload.confirm_single_domain = Boolean(confirmSingleDomain && confirmSingleDomain.checked);
                    }
                }

                const result = await settingsRequest(api, "POST", payload);
                if (confirmSingleDomain) confirmSingleDomain.checked = false;
                if (result.data && dashboardViewSelect) {
                    dashboardViewSelect.value = result.data.dashboard_view;
                    updateSingleDomainControls();
                }
                const mainContent = document.getElementById("mainContent");
                const dashboardModuleId = result.data && result.data.dashboard_module_id != null
                    ? String(result.data.dashboard_module_id)
                    : "";
                const viewChanged = mainContent && (
                    mainContent.dataset.dashboardView !== result.data.dashboard_view ||
                    mainContent.dataset.dashboardModuleId !== dashboardModuleId
                );
                if (mainContent && result.data) {
                    mainContent.dataset.dashboardView = result.data.dashboard_view;
                    mainContent.dataset.dashboardModuleId = dashboardModuleId;
                }
                this.innerHTML = '<i class="fa-solid fa-check"></i> Saved';
                showSettingsMessage("Settings saved successfully.");
                if (viewChanged) {
                    window.location.assign("/dashboard");
                } else {
                    loadSettings();
                }
            } catch (error) {
                showSettingsMessage(error.message);
                this.innerHTML = original;
            } finally {
                this.disabled = false;
                if (this.innerHTML.indexOf("Saved") !== -1) {
                    window.setTimeout(() => { this.innerHTML = original; }, 1500);
                }
            }
        });
    }

    if (document.getElementById("changePassword")) {
        document.getElementById("changePassword").addEventListener("click", async () => {
            const current_password = window.prompt("Enter your current password:");
            if (current_password === null) return;
            const new_password = window.prompt("Enter a new password (at least 8 characters):");
            if (new_password === null) return;
            const confirm = window.prompt("Confirm your new password:");
            if (confirm === null) return;
            if (new_password !== confirm) return showSettingsMessage("The new passwords do not match.");
            try {
                const result = await settingsRequest("/dashboard/settings/password", "POST", { current_password, new_password });
                showSettingsMessage(result.message);
                window.location.assign("/");
            } catch (error) {
                showSettingsMessage(error.message);
            }
        });
    }

    const twoFactorButton = document.getElementById("configureTwoFactor");
    if (twoFactorButton) {
        twoFactorButton.addEventListener("click", async () => {
            const twoFactorEnabled = twoFactorButton.textContent.trim().toLowerCase() === "disable";
            const current_password = window.prompt("Enter your current password:");
            if (current_password === null) return;
            try {
                if (twoFactorEnabled) {
                    const code = window.prompt("Enter a current authenticator code to disable two-factor authentication:");
                    if (code === null) return;
                    const result = await settingsRequest("/dashboard/settings/two-factor/disable", "POST", { current_password, code });
                    twoFactorButton.textContent = "Configure";
                    showSettingsMessage(result.message);
                } else {
                    const setup = await settingsRequest("/dashboard/settings/two-factor/setup", "POST", { current_password });
                    showSettingsMessage("Add this secret to your authenticator app: " + setup.data.secret);
                    const code = window.prompt("Enter the 6-digit code from your authenticator app:");
                    if (code === null) return;
                    const result = await settingsRequest("/dashboard/settings/two-factor/enable", "POST", { code });
                    twoFactorButton.textContent = "Disable";
                    showSettingsMessage(result.message);
                }
            } catch (error) {
                showSettingsMessage(error.message);
            }
        });
    }
}


/* =================================================
   INITIALIZE SETTINGS
================================================= */

/*
 * This is important because your UOMS dashboard
 * loads pages dynamically with fetch().
 */

if (
    document.readyState === "loading"
) {

    document.addEventListener(
        "DOMContentLoaded",
        initializeSettings
    );

}

else {

    initializeSettings();

}

/* =========================================
   UOMS PROFILE INITIALIZATION
========================================= */

function initializeProfile() {
    const root = document.getElementById("mainContent");
    const editButton = root?.querySelector("#editProfileBtn");
    const cancelButton = root?.querySelector("#cancelProfileBtn");
    const profileForm = root?.querySelector("#profileForm");
    const formActions = root?.querySelector("#profileFormActions");
    const feedback = root?.querySelector("#profileFeedback");
    const avatarButton = root?.querySelector("#changeAvatarBtn");
    const avatarInput = root?.querySelector("#avatarInput");
    const removeAvatarButton = root?.querySelector("#removeAvatarBtn");
    const avatar = root?.querySelector("#profileAvatar");
    const passwordDialog = root?.querySelector("#profilePasswordDialog");
    const passwordForm = root?.querySelector("#profilePasswordForm");
    const passwordFeedback = root?.querySelector("#profilePasswordFeedback");

    if (!profileForm) return;

    const fields = Array.from(profileForm.querySelectorAll("input[name]"));
    let originalValues = Object.fromEntries(fields.map(field => [field.name, field.value]));
    const showFeedback = (element, message, isError = false) => {
        if (!element) return;
        element.textContent = message;
        element.hidden = !message;
        element.classList.toggle("is-error", Boolean(isError));
    };
    const setEditing = editing => {
        fields.forEach(field => { field.disabled = !editing; });
        formActions?.classList.toggle("active", editing);
        if (editButton) editButton.style.display = editing ? "none" : "flex";
    };

    editButton?.addEventListener("click", () => {
        showFeedback(feedback, "");
        setEditing(true);
        profileForm.querySelector("input[name='name']")?.focus();
    });

    cancelButton?.addEventListener("click", () => {
        fields.forEach(field => { field.value = originalValues[field.name] ?? ""; });
        showFeedback(feedback, "");
        setEditing(false);
    });

    profileForm.addEventListener("submit", async event => {
        event.preventDefault();
        const submitButton = profileForm.querySelector("button[type='submit']");
        const payload = Object.fromEntries(fields.map(field => [field.name, field.value.trim()]));
        if (submitButton) submitButton.disabled = true;
        showFeedback(feedback, "Saving profile…");
        try {
            const response = await fetch("/dashboard/profile/update", {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Content-Type": "application/json",
                    "X-Requested-With": "XMLHttpRequest"
                },
                body: JSON.stringify(payload)
            });
            const result = await response.json().catch(() => ({}));
            if (!response.ok || result.status !== "success") {
                throw new Error(result.message || "Unable to save your profile.");
            }
            Object.entries(result.data).forEach(([key, value]) => {
                const field = profileForm.querySelector(`[name="${key}"]`);
                if (field) field.value = value ?? "";
            });
            originalValues = Object.fromEntries(fields.map(field => [field.name, field.value]));
            const nameDisplay = root.querySelector("#profileNameDisplay");
            const emailDisplay = root.querySelector("#profileEmailDisplay");
            const roleDisplay = root.querySelector("#profileRoleDisplay");
            if (nameDisplay) nameDisplay.textContent = result.data.name;
            if (emailDisplay) {
                const icon = document.createElement("i");
                icon.className = "fa-regular fa-envelope";
                icon.setAttribute("aria-hidden", "true");
                emailDisplay.replaceChildren(icon, document.createTextNode(` ${result.data.email}`));
            }
            if (roleDisplay) roleDisplay.textContent = result.data.role;
            showFeedback(feedback, result.message || "Profile updated successfully.");
            setEditing(false);
        } catch (error) {
            showFeedback(feedback, error.message || "Unable to save your profile.", true);
        } finally {
            if (submitButton) submitButton.disabled = false;
        }
    });

    avatarButton?.addEventListener("click", () => avatarInput?.click());
    avatarInput?.addEventListener("change", async () => {
        const file = avatarInput.files?.[0];
        if (!file || !avatar) return;
        const allowedTypes = new Set(["image/jpeg", "image/png", "image/webp"]);
        if (!allowedTypes.has(file.type) || file.size > 5 * 1024 * 1024) {
            showFeedback(feedback, "Choose a JPEG, PNG, or WebP image up to 5 MB.", true);
            avatarInput.value = "";
            return;
        }
        const previousSrc = avatar.src;
        const previewUrl = URL.createObjectURL(file);
        avatar.src = previewUrl;
        const formData = new FormData();
        formData.append("profile_image", file);
        avatarButton.disabled = true;
        showFeedback(feedback, "Uploading profile photo…");
        try {
            const response = await fetch("/dashboard/profile/photo", {
                method: "POST",
                credentials: "same-origin",
                headers: { "X-Requested-With": "XMLHttpRequest" },
                body: formData
            });
            const result = await response.json().catch(() => ({}));
            if (!response.ok || result.status !== "success") {
                throw new Error(result.message || "Unable to update your profile photo.");
            }
            avatar.src = result.photo_url;
            if (removeAvatarButton) removeAvatarButton.hidden = false;
            showFeedback(feedback, result.message);
            const topbarAvatar = document.querySelector(".profile_trigger .profile_img");
            if (topbarAvatar) topbarAvatar.src = result.photo_url;
        } catch (error) {
            avatar.src = previousSrc;
            showFeedback(feedback, error.message || "Unable to update your profile photo.", true);
        } finally {
            URL.revokeObjectURL(previewUrl);
            avatarInput.value = "";
            avatarButton.disabled = false;
        }
    });

    removeAvatarButton?.addEventListener("click", async () => {
        if (!window.confirm("Remove your profile photo?")) return;
        removeAvatarButton.disabled = true;
        try {
            const response = await fetch("/dashboard/profile/photo", {
                method: "DELETE",
                credentials: "same-origin",
                headers: { "X-Requested-With": "XMLHttpRequest" }
            });
            const result = await response.json().catch(() => ({}));
            if (!response.ok || result.status !== "success") {
                throw new Error(result.message || "Unable to remove your profile photo.");
            }
            if (avatar) avatar.src = result.photo_url;
            removeAvatarButton.hidden = true;
            const topbarAvatar = document.querySelector(".profile_trigger .profile_img");
            if (topbarAvatar) topbarAvatar.src = result.photo_url;
            showFeedback(feedback, result.message);
        } catch (error) {
            showFeedback(feedback, error.message || "Unable to remove your profile photo.", true);
        } finally {
            removeAvatarButton.disabled = false;
        }
    });

    passwordForm?.addEventListener("click", event => {
        if (event.target.closest("[data-close-profile-password]") && passwordDialog?.open) {
            passwordDialog.close();
        }
    });
    passwordForm?.addEventListener("submit", async event => {
        event.preventDefault();
        const data = new FormData(passwordForm);
        const values = Object.fromEntries(data.entries());
        if (values.new_password !== values.confirm_password) {
            showFeedback(passwordFeedback, "The new passwords do not match.", true);
            passwordForm.querySelector("#profileConfirmPassword")?.focus();
            return;
        }
        const submit = passwordForm.querySelector("#profilePasswordSubmit");
        if (submit) submit.disabled = true;
        showFeedback(passwordFeedback, "Updating password…");
        try {
            const response = await fetch("/dashboard/profile/password", {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Content-Type": "application/json",
                    "X-Requested-With": "XMLHttpRequest"
                },
                body: JSON.stringify(values)
            });
            const result = await response.json().catch(() => ({}));
            if (!response.ok || result.status !== "success") {
                throw new Error(result.message || "Unable to update password.");
            }
            showFeedback(passwordFeedback, "Password changed. Signing you out…");
            window.setTimeout(() => window.location.reload(), 900);
        } catch (error) {
            showFeedback(passwordFeedback, error.message || "Unable to update password.", true);
            if (submit) submit.disabled = false;
        }
    });
}


/*
=========================================
    CHANGE PASSWORD
=========================================
*/

function changePassword() {
    const root = document.getElementById("mainContent");
    const dialog = root?.querySelector("#profilePasswordDialog");
    if (!dialog) return;
    root.querySelector("#profilePasswordForm")?.reset();
    const feedback = root.querySelector("#profilePasswordFeedback");
    if (feedback) {
        feedback.textContent = "";
        feedback.hidden = true;
        feedback.classList.remove("is-error");
    }
    if (!dialog.open) dialog.showModal();
    window.setTimeout(() => root.querySelector("#profileCurrentPassword")?.focus(), 0);
}

//Quick actions.create new
/* =========================================
   CREATE NEW MODAL
========================================= */

const createOverlay = document.getElementById("createNewOverlay");
const createMenuView = document.getElementById("createMenuView");
const createContentView = document.getElementById("createContentView");
const createBackBtn = document.getElementById("createBackBtn");
const createModalTitle = document.getElementById("createModalTitle");
const createModalDescription = document.getElementById("createModalDescription");

/* =========================================
   OPEN MODAL
========================================= */
function openCreateNew(){
    createOverlay.classList.add("visible");
    document.body.style.overflow = "hidden";
    showCreateMenu();
}

/* =========================================
   CLOSE MODAL
========================================= */
function closeCreateNew(){
    createOverlay.classList.remove("visible");
    document.body.style.overflow = "";
    // Reset modal to main menu
    showCreateMenu();
}

/* =========================================
   SHOW MAIN CREATE MENU
========================================= */
function showCreateMenu(){
    createMenuView.classList.add("active");
    createContentView.classList.remove("active");
    createBackBtn.classList.remove("visible");
    createModalTitle.textContent = "Create New";
    createModalDescription.textContent = "Choose what you would like to create.";
}

/* =========================================
   HANDLE CREATION ACTION
========================================= */
async function createItem(type){
    /*
    Keep modal open.
    Replace the main creation menu
    with the requested partial.
    */
    createMenuView.classList.remove("active");
    createContentView.classList.add("active");
    createBackBtn.classList.add("visible");

    try{
        const response = await fetch(`/dashboard/create/${type}`);

        if(!response.ok){
            throw new Error(
                "Failed to load creation form"
            );
        }

        const html = await response.text();
        createContentView.innerHTML = html;
        const titles = {
            record: [
                "New Record",
                "Create a new operational record."
            ],

            transaction: [
                "New Transaction",
                "Record a new business transaction."
            ],

            task: [
                "New Task",
                "Create and assign a task."
            ],

            contact: [
                "New Contact",
                "Add a person or organization."
            ],

            document: [
                "New Document",
                "Create a new business document."
            ],

            custom: [
                "More Options",
                "Explore additional creation options."
            ]
        };


        if(titles[type]){
            createModalTitle.textContent =  titles[type][0];
            createModalDescription.textContent = titles[type][1];
        }
    }

    catch(error){
        console.error(
            "Failed to load creation partial:",
            error
        );

        createContentView.innerHTML = `
            <div class="creation_error">
                <i class="fa-solid fa-triangle-exclamation"></i>
                <h3>
                    Unable to load
                </h3>
                <p>
                    Something went wrong while loading
                    this creation form.
                </p>
                <button onclick="backToCreateMenu()">
                    Go Back
                </button>
            </div>
        `;
    }
}

/* =========================================
   BACK TO CREATE MENU
========================================= */
function backToCreateMenu(){
    showCreateMenu();
}
loadlocation

/* =========================================
   SAVE CREATION
========================================= */
function saveCreation(type){
    console.log(
        "Saving new:",
        type
    );
    /*
    Later:

    fetch("/dashboard/create", {
        method: "POST",
        body: ...
    });

    */

}

/* =========================================================
   UOMS LOCATION PICKER
========================================================= */


/* =========================================================
   INITIALIZE LOCATION PICKER
========================================================= */
function initializeLocationPicker() {
    const mapElement = document.getElementById("locationMap");
    /*
    IMPORTANT:
    If the location page is not currently loaded,
    do nothing.

    This prevents location code from affecting
    your dashboard home page.
    */

    if (!mapElement) {
        return;
    }

    observeCurrentLocationPermission();


    /*Make sure Leaflet is available.*/
    if (typeof L === "undefined") {
        console.error("Leaflet is not loaded.");
        return;
    }

    /*
    Prevent duplicate map initialization.

    This is important because your pages
    are loaded dynamically using AJAX.
    */

    if (locationMap) {
        locationMap.remove();
        locationMap = null;
        locationMarker = null;
    }


    /*
    =========================================
    CREATE MAP
    =========================================

    Start in Kenya.

    This is only the default position.
    It is NOT treated as the selected location.
    */

    locationMap = L.map(
        "locationMap",
        {
            zoomControl: false
        }
    ).setView(
        [-1.286389, 36.817223],
        6
    );


    /*
    =========================================
    ZOOM CONTROL
    =========================================
    */

    L.control.zoom({
        position: "bottomright"
    }).addTo(
        locationMap
    );


    /*
    =========================================
    STANDARD MAP
    =========================================
    */

    standardMapLayer = L.tileLayer(

        "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",

        {
            maxZoom: 19,

            attribution:
                '&copy; OpenStreetMap contributors'
        }

    ).addTo(
        locationMap
    );


    /*
    =========================================
    SATELLITE / AERIAL MAP
    =========================================

    Esri World Imagery provides satellite
    and aerial imagery.
    */

    satelliteMapLayer = L.tileLayer(

        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",

        {
            maxZoom: 19,

            attribution:
                "Tiles &copy; Esri"
        }

    );


    /*
    =========================================
    MAP LAYER CONTROL
    =========================================

    Allows user to switch between:

    - Standard Map
    - Satellite / Aerial
    */

    const baseMaps = {

        "Standard Map":
            standardMapLayer,

        "Satellite / Aerial":
            satelliteMapLayer

    };


    L.control.layers(
        baseMaps,
        null,
        {
            position: "topright"
        }
    ).addTo(
        locationMap
    );


    /*
    =========================================
    MAP CLICK
    =========================================

    User can click ANY point.

    The exact latitude and longitude
    are captured.
    */

    locationMap.on(
        "click",
        function(event) {

            const latitude =
                event.latlng.lat;

            const longitude =
                event.latlng.lng;


            selectLocation(

                latitude,

                longitude

            );

        }
    );


    /*
    =========================================
    SEARCH
    =========================================
    */

    const searchButton =
        document.getElementById(
            "searchLocationBtn"
        );


    if (searchButton) {

        searchButton.onclick =
            searchLocation;

    }


    /*
    =========================================
    SEARCH ENTER KEY
    =========================================
    */

    const searchInput =
        document.getElementById(
            "locationSearch"
        );


    if (searchInput) {

        searchInput.onkeydown =
            function(event) {

                if (
                    event.key === "Enter"
                ) {

                    event.preventDefault();

                    searchLocation();

                }

            };

    }


    /*
    =========================================
    CURRENT LOCATION
    =========================================
    */

    const currentLocationButton =
        document.getElementById(
            "useCurrentLocation"
        );


    if (currentLocationButton) {

        currentLocationButton.onclick =
            useCurrentLocation;

    }


    /*
    =========================================
    STREET VIEW
    =========================================
    */

    const streetViewButton =
        document.getElementById(
            "streetViewBtn"
        );


    if (streetViewButton) {

        streetViewButton.onclick =
            openStreetView;

    }


    /*
    =========================================
    SAVE LOCATION
    =========================================
    */

    const saveLocationButton =
        document.getElementById(
            "saveLocationBtn"
        );


    if (saveLocationButton) {

        saveLocationButton.onclick =
            saveLocation;

    }


    /*
    =========================================
    CLEAR LOCATION
    =========================================
    */

    const clearLocationButton =
        document.getElementById(
            "clearLocationBtn"
        );


    if (clearLocationButton) {

        clearLocationButton.onclick =
            clearSelectedLocation;

    }


    /*
    =========================================
    IMPORTANT FOR AJAX CONTENT
    =========================================

    Leaflet sometimes calculates incorrect
    dimensions when initialized inside a
    hidden/dynamic container.

    invalidateSize() fixes that.
    */

    setTimeout(
        function() {

            if (locationMap) {

                locationMap.invalidateSize();

            }

        },
        200
    );

}


/*
Read permission state without requesting the device location. The actual
geolocation request stays in the button click handler so browsers that require
a user gesture can show their native permission prompt.
*/
function observeCurrentLocationPermission() {
    if (!navigator.permissions || typeof navigator.permissions.query !== "function") {
        return;
    }

    navigator.permissions.query({ name: "geolocation" })
        .then(function(permissionStatus) {
            if (currentLocationPermissionStatus) {
                currentLocationPermissionStatus.onchange = null;
            }

            currentLocationPermissionStatus = permissionStatus;
            currentLocationPermissionState = permissionStatus.state;
            permissionStatus.onchange = function() {
                currentLocationPermissionState = permissionStatus.state;
            };
        })
        .catch(function() {
            // Some browsers do not expose geolocation through Permissions API.
            // The user-initiated geolocation request below remains the fallback.
        });
}


/* =========================================================
   SELECT LOCATION
========================================================= */

function selectLocation(
    latitude,
    longitude
) {

    /*
    Convert values to numbers.
    */

    selectedLatitude =
        parseFloat(latitude);

    selectedLongitude =
        parseFloat(longitude);


    /*
    Validate coordinates.
    */

    if (
        isNaN(selectedLatitude) ||
        isNaN(selectedLongitude)
    ) {

        console.error(
            "Invalid coordinates."
        );

        return;

    }


    /*
    =========================================
    REMOVE OLD MARKER
    =========================================
    */

    if (locationMarker) {

        locationMap.removeLayer(
            locationMarker
        );

    }


    /*
    =========================================
    CREATE NEW MARKER
    =========================================
    */

    locationMarker =
        L.marker(
            [
                selectedLatitude,

                selectedLongitude
            ],
            {
                draggable: true
            }
        )
        .addTo(
            locationMap
        );


    /*
    =========================================
    DRAG MARKER
    =========================================

    User can fine-tune the exact position
    by dragging the marker.
    */

    locationMarker.on(
        "dragend",
        function(event) {

            const position =
                event.target.getLatLng();


            selectLocation(

                position.lat,

                position.lng

            );

        }
    );


    /*
    =========================================
    CENTER MAP
    =========================================
    */

    locationMap.flyTo(

        [
            selectedLatitude,

            selectedLongitude
        ],

        17,

        {
            duration: 1.2
        }

    );


    /*
    =========================================
    UPDATE COORDINATES UI
    =========================================
    */

    updateLocationUI();


    /*
    =========================================
    REVERSE GEOCODING
    =========================================

    Convert coordinates into
    a readable address.
    */

    reverseGeocode(

        selectedLatitude,

        selectedLongitude

    );


    /*
    =========================================
    ENABLE ACTION BUTTONS
    =========================================
    */

    const streetViewButton =
        document.getElementById(
            "streetViewBtn"
        );


    if (streetViewButton) {

        streetViewButton.disabled =
            false;

    }


    const saveLocationButton =
        document.getElementById(
            "saveLocationBtn"
        );


    if (saveLocationButton) {

        saveLocationButton.disabled =
            false;

    }


    /*
    =========================================
    SHOW LOCATION STATUS
    =========================================
    */

    const status =
        document.getElementById(
            "locationStatus"
        );


    if (status) {

        status.textContent =
            "Location selected. You can fine-tune the marker or save it.";

        status.classList.add(
            "success"
        );

    }

}


/* =========================================================
   UPDATE LOCATION UI
========================================================= */

function updateLocationUI() {

    const latitudeElement =
        document.getElementById(
            "latitude"
        );


    const longitudeElement =
        document.getElementById(
            "longitude"
        );


    const selectedLocationElement =
        document.getElementById(
            "selectedLocation"
        );


    if (latitudeElement) {

        latitudeElement.textContent =

            selectedLatitude !== null

                ? selectedLatitude

                : "Not selected";

    }


    if (longitudeElement) {

        longitudeElement.textContent =

            selectedLongitude !== null

                ? selectedLongitude

                : "Not selected";

    }


    if (selectedLocationElement) {

        if (
            selectedLatitude !== null &&
            selectedLongitude !== null
        ) {

            selectedLocationElement.textContent =

                `${selectedLatitude.toFixed(6)}, ${selectedLongitude.toFixed(6)}`;

        }

        else {

            selectedLocationElement.textContent =
                "No location selected";

        }

    }

}


/* =========================================================
   SEARCH LOCATION
========================================================= */

async function searchLocation() {

    const searchInput =
        document.getElementById(
            "locationSearch"
        );


    if (!searchInput) {

        return;

    }


    const query =
        searchInput.value.trim();


    if (!query) {

        alert(
            "Enter a location, property name, town or landmark to search."
        );

        searchInput.focus();

        return;

    }


    /*
    Loading state
    */

    const searchButton =
        document.getElementById(
            "searchLocationBtn"
        );


    if (searchButton) {

        searchButton.disabled =
            true;

        searchButton.textContent =
            "Searching...";

    }


    try {

        /*
        Nominatim geocoding.

        Example searches:

        Turasha
        Nairobi
        Turasha, Kenya
        A specific street
        A landmark
        A building
        */

        const response =

            await fetch(

                `https://nominatim.openstreetmap.org/search` +

                `?format=json` +

                `&addressdetails=1` +

                `&limit=5` +

                `&q=${encodeURIComponent(query)}`

            );


        if (!response.ok) {

            throw new Error(
                "Location search failed."
            );

        }


        const results =
            await response.json();


        if (
            !results ||
            results.length === 0
        ) {

            alert(
                "Location could not be found. Try adding the town, county or country."
            );

            return;

        }


        /*
        Select first result.

        Later, you can display all
        results in a dropdown.
        */

        const result =
            results[0];


        const latitude =
            parseFloat(
                result.lat
            );


        const longitude =
            parseFloat(
                result.lon
            );


        /*
        Set selected location.
        */

        selectLocation(

            latitude,

            longitude

        );


        /*
        Display address.
        */

        selectedAddress =
            result.display_name;


        const addressElement =
            document.getElementById(
                "selectedAddress"
            );


        if (addressElement) {

            addressElement.textContent =
                selectedAddress;

        }


    }

    catch (error) {

        console.error(
            "Location search failed:",
            error
        );

        alert(
            "Unable to search for the location. Please try again."
        );

    }

    finally {

        if (searchButton) {

            searchButton.disabled =
                false;

            searchButton.textContent =
                "Search";

        }

    }

}


/* =========================================================
   USE CURRENT DEVICE LOCATION
========================================================= */

function useCurrentLocation() {
    if (!navigator.geolocation) {
        alert("Your browser does not support location services. You can still search or select a point on the map.");
        return;
    }

    if (currentLocationPermissionState === "denied") {
        alert("Location access is currently blocked for this site. Change Location to Allow in your browser's site permissions, then reopen this picker and try again. You can still search or select a point on the map.");
        return;
    }

    // Ask before requesting the browser's own location permission. Keep the
    // geolocation call in this click handler to preserve the browser gesture.
    if (
        currentLocationPermissionState !== "granted" &&
        !window.confirm("May UOMS use your device location to set this point? Your browser may show a separate permission prompt.")
    ) {
        return;
    }

    const button = document.getElementById("useCurrentLocation");
    const restoreButton = function() {
        if (button) {
            button.disabled = false;
            button.textContent = "Use My Location";
        }
    };

    if (button) {
        button.disabled = true;
        button.textContent = "Locating...";
    }

    try {
        navigator.geolocation.getCurrentPosition(
            function(position) {
                currentLocationPermissionState = "granted";
                selectLocation(
                    position.coords.latitude,
                    position.coords.longitude
                );
                restoreButton();
            },
            function(error) {
                console.error("Geolocation error:", error);
                restoreButton();

                if (error.code === error.PERMISSION_DENIED) {
                    currentLocationPermissionState = "denied";
                    alert("Your browser blocked location access. Set Location to Allow in this site's browser permissions, then reopen this picker and try again. You can still search or select a point on the map.");
                    return;
                }

                if (error.code === error.TIMEOUT) {
                    alert("The browser could not determine your location in time. Please try again, or search/select the location on the map.");
                    return;
                }

                alert("Unable to determine your current location. Please try again, or search/select the location on the map.");
            },
            {
                enableHighAccuracy: true,
                timeout: 15000,
                maximumAge: 0
            }
        );
    } catch (error) {
        console.error("Could not request browser location:", error);
        restoreButton();
        alert("The browser could not start location detection. Check this site's permissions and try again.");
    }
}


/* =========================================================
   REVERSE GEOCODING
========================================================= */

async function reverseGeocode(

    latitude,

    longitude

) {

    const addressElement =
        document.getElementById(
            "selectedAddress"
        );


    if (addressElement) {

        addressElement.textContent =
            "Finding address...";

    }


    try {

        const response =

            await fetch(

                `https://nominatim.openstreetmap.org/reverse` +

                `?format=json` +

                `&addressdetails=1` +

                `&lat=${latitude}` +

                `&lon=${longitude}`

            );


        if (!response.ok) {

            throw new Error(
                "Reverse geocoding failed."
            );

        }


        const data =
            await response.json();


        if (
            data &&
            data.display_name
        ) {

            selectedAddress =
                data.display_name;


            if (addressElement) {

                addressElement.textContent =
                    selectedAddress;

            }

        }

        else {

            if (addressElement) {

                addressElement.textContent =
                    "Address not available";

            }

        }

    }

    catch (error) {

        console.error(
            "Reverse geocoding failed:",
            error
        );


        if (addressElement) {

            addressElement.textContent =
                "Address lookup unavailable";

        }

    }

}


/* =========================================================
   OPEN GOOGLE STREET VIEW
========================================================= */

function openStreetView() {

    /*
    Ensure a location has been selected.
    */

    if (

        selectedLatitude === null ||

        selectedLongitude === null

    ) {

        alert(
            "Please select a location on the map first."
        );

        return;

    }


    /*
    Google Street View URL.

    Google attempts to find Street View
    imagery at or near these coordinates.
    */

    const streetViewUrl =

        "https://www.google.com/maps/@?api=1" +

        "&map_action=pano" +

        `&viewpoint=${selectedLatitude},${selectedLongitude}`;


    /*
    Open in a new browser tab.
    */

    window.open(

        streetViewUrl,

        "_blank",

        "noopener,noreferrer"

    );

}


/* =========================================================
   CLEAR SELECTED LOCATION
========================================================= */

function clearSelectedLocation() {

    selectedLatitude =
        null;

    selectedLongitude =
        null;

    selectedAddress =
        "";


    /*
    Remove marker.
    */

    if (
        locationMarker &&
        locationMap
    ) {

        locationMap.removeLayer(
            locationMarker
        );

    }


    locationMarker =
        null;


    /*
    Reset UI.
    */

    updateLocationUI();


    const addressElement =
        document.getElementById(
            "selectedAddress"
        );


    if (addressElement) {

        addressElement.textContent =
            "No location selected";

    }


    /*
    Disable buttons.
    */

    const streetViewButton =
        document.getElementById(
            "streetViewBtn"
        );


    if (streetViewButton) {

        streetViewButton.disabled =
            true;

    }


    const saveLocationButton =
        document.getElementById(
            "saveLocationBtn"
        );


    if (saveLocationButton) {

        saveLocationButton.disabled =
            true;

    }


    const status =
        document.getElementById(
            "locationStatus"
        );


    if (status) {

        status.textContent =
            "Search for a location or click anywhere on the map.";

        status.classList.remove(
            "success"
        );

    }

}


/* =========================================================
   SAVE LOCATION
========================================================= */
function saveLocation() {
    activeLocationButton.dataset.location = selectedAddress;
    activeLocationButton.dataset.latitude = selectedLatitude;
    activeLocationButton.dataset.longitude = selectedLongitude;
    if (selectedLatitude === null || selectedLongitude === null) {
        alert("Please select a location first.");
        return;
    }

    const locationData = {
        latitude: selectedLatitude,
        longitude: selectedLongitude,
        address: selectedAddress
    };

    closeLocationModal();

    if (activeLocationButton) {
        const textSpan = activeLocationButton.querySelector(".location_text");
        const resultField = activeLocationButton.dataset.locationResultField
            ? document.getElementById(activeLocationButton.dataset.locationResultField)
            : null;

        if (resultField) {
            resultField.textContent = locationData.address;
        }

        if (textSpan) {
            textSpan.textContent = activeLocationButton.dataset.locationDisplay === "address"
                ? locationData.address
                : `${locationData.address} | lat: ${selectedLatitude}, long: ${selectedLongitude}`;
        } else if (!resultField) {
            activeLocationButton.innerHTML = `
                <i class="fa-solid fa-location-dot"></i>
                <span class="location_text">
                    ${activeLocationButton.dataset.locationDisplay === "address"
                        ? locationData.address
                        : `${locationData.address} | lat: ${selectedLatitude}, long: ${selectedLongitude}`}
                </span>
            `;
        }
        const latitudeField = activeLocationButton.dataset.latitudeField
            ? document.getElementById(activeLocationButton.dataset.latitudeField)
            : null;
        const longitudeField = activeLocationButton.dataset.longitudeField
            ? document.getElementById(activeLocationButton.dataset.longitudeField)
            : null;
        if (latitudeField) latitudeField.value = locationData.latitude;
        if (longitudeField) longitudeField.value = locationData.longitude;
        const addressField = activeLocationButton.dataset.addressField
            ? document.getElementById(activeLocationButton.dataset.addressField)
            : null;
        if (addressField) addressField.value = locationData.address;
        const locationStatus = activeLocationButton.dataset.locationStatusField
            ? document.getElementById(activeLocationButton.dataset.locationStatusField)
            : null;
        if (locationStatus) locationStatus.textContent = "Location captured";
    }

    return locationData;
}

/* =========================================
   OPEN MODULE
========================================= */
async function openModule(moduleName, moduleStatus, moduleCode = null) {

    if (!moduleName) {
        console.error("openModule(): module name is required.");
        return;
    }

    const status = String(moduleStatus || "").trim();
    /*MODULE UNDER MAINTENANCE*/
    if (status === "Maintenance") {
        console.log(`Module "${moduleName}" is currently under maintenance.`);
        return;
    }


    /* MODULE ALREADY CONFIGURED* This is also used during the initial login flow.*/
    if (status === "Configured") {
        await openConfiguredModule(moduleName);

        return;
    }


    /*
     * ---------------------------------------------------------
     * MODULE NOT CONFIGURED
     * ---------------------------------------------------------
     */

    try {

        /*Store the currently selected module.*/
        selectedModule = moduleName;

        //Request configuration modal from Flask. */
        const response = await fetch(
            "/dashboard",
            {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                },
                body: JSON.stringify({
                    moduleName: moduleName,
                    flag: "config_modal"
                })
            }
        );


        /*
         * Flask returned an error.
         */
        if (!response.ok) {
            const errorText = await response.text();
            console.error("Server returned:",response.status,errorText);
            throw new Error(`Failed to load configuration modal. ` +`Server status: ${response.status}`);
        }


        /*Read returned HTML.*/
        const html = await response.text();
        if (!html.trim()) {
            throw new Error("The server returned an empty configuration modal.");
        }


        /*
         * Remove an existing configuration modal.
         *
         * This prevents duplicate IDs when the user
         * opens configuration repeatedly.
         */
        const existingModal = document.getElementById("moduleConfigOverlay");
        if (existingModal) {
            existingModal.remove();
        }


        //Insert the configuration modal.
        document.body.insertAdjacentHTML("beforeend",html);
        //Find the newly inserted modal.
        const modal = document.getElementById("moduleConfigOverlay");

        if (!modal) {
            throw new Error("Configuration modal HTML was returned, " + "but #moduleConfigOverlay was not found.");
        }


        //Update displayed module name.
        const moduleNameElement = document.getElementById("configModuleName");
        if (moduleNameElement) {
            moduleNameElement.textContent = moduleName;
        }

        /*
         * Reset configuration wizard.
         */
        currentConfigStep = 1;
        updateConfigurationStep();

        /*
         * Show modal after insertion.
         */
        requestAnimationFrame(() => {
            modal.classList.add("active");

        });

        /*
         * Prevent dashboard background scrolling.
         */
        document.body.style.overflow = "hidden";

    }

    catch (error) {
        console.error("Failed to load module configuration:", error);
    }

}
/**
 * Determines what should appear in #mainContent immediately
 * after the dashboard shell has loaded.
 *
 * Multi-domain:
 *      home.html is already rendered by Flask.
 *
 * Single-domain:
 *      Open the module configuration or configured module.
 */
function initializeDashboardEntry() {
    const mainContent = document.getElementById("mainContent");

    if (!mainContent) {
      console.warn("Dashboard: #mainContent not found.");
      return;
    }

    const initialView = mainContent.dataset.initialView;
    const moduleName = mainContent.dataset.moduleName;
    const moduleCode = mainContent.dataset.moduleCode;
    const moduleStatus = mainContent.dataset.moduleStatus;

    // Multi-domain: home.html is already inside mainContent.
    if (initialView === "home") {
        initializeDashboardHome();
        return;
    }

    // Single-domain: a module must be available.
    if (!moduleName) {
        console.warn("No initial module supplied.");
        return;
    }

    // Not configured → request first module access through the billing modal.
    if (initialView === "configuration") {
        openModule(moduleName, moduleStatus, moduleCode, mainContent.dataset.billingRequired === "true");
        return;
    }

    // Configured → load the module into mainContent.
    if (initialView === "module") {
        openConfiguredModule(moduleCode || moduleName);
        return;
    }
}

async function loadDashboardHome() {
    if (!mainContent) {
        console.error("Dashboard home could not be refreshed: #mainContent is missing.");
        return;
    }

    try {
        mainContent.classList.add("loading");
        const response = await fetch(
            (window.UOMS_ENDPOINTS && window.UOMS_ENDPOINTS.homeContent) || "/dashboard/home-content",
            { headers: { "X-Requested-With": "XMLHttpRequest" }, credentials: "same-origin" }
        );
        if (!response.ok) {
            throw new Error("HTTP " + response.status + ": " + await response.text());
        }

        clearBillingCountdowns(mainContent);
        mainContent.innerHTML = await response.text();
        mainContent.dataset.initialView = "home";
        mainContent.dataset.billingRequired = "false";
        mainContent.dataset.moduleName = "";
        mainContent.dataset.moduleCode = "";
        mainContent.dataset.moduleStatus = "";
        updateSystemBreadcrumb("home");
        initializeDashboardHome();
        document.querySelectorAll(".sidebar_menu li").forEach((item) => item.classList.remove("active"));
        const homeLink = document.querySelector('.sidebar_menu a[data-page="home"]');
        if (homeLink) homeLink.parentElement.classList.add("active");
    } catch (error) {
        console.error("Failed to refresh dashboard home:", error);
    } finally {
        mainContent.classList.remove("loading");
    }
}
window.loadDashboardHome = loadDashboardHome;

async function loadModulePage(url, pageName) {
    const mainContent = document.getElementById("mainContent");
    if (!mainContent) {
        console.error("mainContent not found.");
        return;
    }
    try {
        mainContent.classList.add("loading");

        const response = await fetch(url, {
            headers: {
                "X-Requested-With": "XMLHttpRequest"
            }
        });

        if (!response.ok) {
            const responseText = await response.text();
            let errorData = {};
            try { errorData = responseText ? JSON.parse(responseText) : {}; } catch (_) {}
            if (response.status === 402 && errorData.code === "organization_subscription_required") {
                window.location.replace(errorData.redirect_url || "/dashboard");
                return;
            }
            if (response.status === 402 && errorData.code === "module_payment_required") {
                mainContent.replaceChildren();
                const error = document.createElement("section");
                error.className = "page_error";
                const icon = document.createElement("i");
                icon.className = "fa-solid fa-lock";
                const heading = document.createElement("h2");
                heading.textContent = "Module access needs payment";
                const message = document.createElement("p");
                message.textContent = errorData.message || "This module needs its own confirmed billing coverage before it can be opened.";
                const billingButton = document.createElement("button");
                billingButton.type = "button";
                billingButton.textContent = "Review workspace billing";
                billingButton.addEventListener("click", () => openWorkspaceBillingPage());
                error.append(icon, heading, message, billingButton);
                mainContent.append(error);
                mainContent.classList.remove("loading");
                return;
            }
            throw new Error(errorData.message || `HTTP error: ${response.status}`);
        }

        const html = await response.text();

        // Inject module into the existing dashboard
        clearBillingCountdowns(mainContent);
        mainContent.innerHTML = html;

        mainContent.classList.remove("loading");

        // Initialize only after the HTML exists
        initializePage(pageName);

    } catch (error) {
        console.error("Failed to load module:", error);

        mainContent.innerHTML = `<div class="page_error"><i class="fa-solid fa-triangle-exclamation"></i><h2>Unable to load module</h2><p>Please try again.</p></div>`;

        mainContent.classList.remove("loading");
    }
}

/* OPEN CONFIGURED MODULE 
function openConfiguredModule(moduleName) {
    console.log("Opening configured module:", moduleName);
    switch (moduleName) {
        case "Property Management":
            return loadModulePage("/real-estate/", "real-estate");

        case "Construction":
            return loadModulePage("/construction/", "construction");

        case "Retail & Commerce":
            return loadModulePage("/retail/", "retail");

        case "business registration":
            window.location.href = "/business";
            break;

        case "digital payments":
            window.location.href = "/payments";
            break;

        default:
            alert(moduleName + " module is not yet configured.");
    }
}*/

async function openConfiguredModule(moduleCode) {
    const moduleRoutes = {
        "Property Management": "/real-estate/",
        "Retail & Commerce": "/retail/",
        "hospitality": "/dashboard/hospitality",
        "Construction": "/construction/"
    };

    const url = moduleRoutes[moduleCode];

    //console.log("module name::: ", url)

    if (!url) {
        console.error(`No route configured for module: ${moduleCode}`);
        return;
    }
    if (moduleCode === "Property Management"){
      await loadModulePage(url, "real-estate");
      return;
    }

    if (moduleCode === "Retail & Commerce"){
      await loadModulePage(url, "retail");
            return;
    }

    if (moduleCode === "Construction"){
      await loadModulePage(url, "construction");
      return;
    }
}

/* =========================================
   OPEN LOCATION MODAL
========================================= */

async function loadlocation(clickedLink) {
    activeLocationButton = clickedLink;

    // Prevent duplicate modal
    if (document.getElementById("locationModalOverlay")) {
        return;
    }

    try {

        const response = await fetch(
            "/dashboard/location",
            {
                headers: {
                    "X-Requested-With": "XMLHttpRequest"
                }
            }
        );

        if (!response.ok) {

            throw new Error(
                `HTTP error: ${response.status}`
            );

        }


        // Get HTML returned by Flask
        const html = await response.text();


        /*CREATE OVERLAY*/
        const overlay = document.createElement("div");
        overlay.id = "locationModalOverlay";
        overlay.className = "location_modal_overlay";

        /*CREATE MODAL*/
        const modal = document.createElement("div");
        modal.className = "location_modal";

        /*CREATE HEADER*/
        const header = document.createElement("div");
        header.className = "location_modal_header";

        const title = document.createElement("h3");
        title.innerHTML = `
            <i class="fa-solid fa-location-dot"></i>
            Select Location
        `;


        /*CLOSE BUTTON*/
        const closeButton = document.createElement("button");
        closeButton.type = "button";
        closeButton.className = "location_modal_close";
        closeButton.innerHTML = "&times;";
        closeButton.setAttribute("aria-label", "Close location picker");

        //CLOSE FUNCTION
        closeButton.onclick = closeLocationModal;

        //BUILD HEADER
        header.appendChild(title);
        header.appendChild(closeButton);


        //CONTENT
        const content = document.createElement("div");
        content.className = "location_modal_content";

        // Insert HTML returned by Flask
        content.innerHTML = html;


        //BUILD MODAL
        modal.appendChild(header);
        modal.appendChild(content);


        /*BUILD OVERLAY*/
        overlay.appendChild(modal);


        /*ADD TO DOCUMENT*/

        document.body.appendChild(overlay);

        //PREVENT BACKGROUND SCROLL
        locationModalPreviousOverflow = document.body.style.overflow;
        document.body.style.overflow = "hidden";
        //SHOW MODAL
        requestAnimationFrame(() => {
            overlay.classList.add("active");
        });


        /*
        =========================================
        INITIALIZE LOCATION PICKER
        =========================================
        */

        if (typeof initializeLocationPicker === "function") {
            initializeLocationPicker();
        }
    }

    catch (error) {
        console.error("Failed to load location modal:", error);
    }
}


/* =========================================
   CLOSE LOCATION MODAL
========================================= */
function closeLocationModal() {
    const overlay = document.getElementById("locationModalOverlay");
    if (overlay) {
        overlay.classList.remove("active");
    }

    document.body.style.overflow = locationModalPreviousOverflow ?? "";
    locationModalPreviousOverflow = null;
    if (!overlay) {
        return;
    }
    /*
    Remove modal after
    closing animation
    */

    setTimeout(() => {
        overlay.remove();
    }, 300);

}

openModule
loadModulePage
openConfiguredModule
