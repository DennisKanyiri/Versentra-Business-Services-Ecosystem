(function () {
  "use strict";

  var SEARCH_KEY = "versentra:public-rental-search";
  var REQUEST_KEY = "versentra:public-rental-request";

  function initializeRentalDiscovery() {
    var root = document.getElementById("rentalDiscoveryPage");
    if (!root || root.dataset.initialized === "true") return;
    root.dataset.initialized = "true";

    var status = document.getElementById("rentalPageStatus");
    var resultsSection = document.getElementById("rentalPageResults");
    var resultCount = document.getElementById("rentalPageResultCount");
    var resultList = document.getElementById("rentalPageResultList");
    var propertySection = document.getElementById("rentalPageProperty");
    var propertyContent = document.getElementById("rentalPagePropertyContent");
    var unitDialog = document.getElementById("rentalUnitsDialog");
    var unitDialogTitle = document.getElementById("rentalUnitsDialogTitle");
    var unitDialogStatus = document.getElementById("rentalUnitDialogStatus");
    var unitList = document.getElementById("rentalVacantUnitList");
    var selectedUnitSection = document.getElementById("rentalSelectedUnit");
    var selectedUnitContent = document.getElementById("rentalSelectedUnitContent");
    var requestForm = document.getElementById("rentalAvailabilityForm");
    var requestFormMessage = document.getElementById("rentalAvailabilityFormMessage");
    var requestFormUnitSummary = document.getElementById("rentalAvailabilityUnitSummary");
    var requestStatusSection = document.getElementById("rentalAvailabilityStatus");
    var requestStatusLabel = document.getElementById("rentalAvailabilityStatusLabel");
    var requestStatusMessage = document.getElementById("rentalAvailabilityStatusMessage");
    var submitRequestButton = document.getElementById("rentalSubmitAvailability");
    var refreshRequestButton = document.getElementById("rentalRefreshAvailabilityStatus");
    var recentRequestBox = document.getElementById("rentalLatestRequest");
    var recentRequestText = document.getElementById("rentalLatestRequestText");

    var searchState = null;
    var properties = [];
    var activeProperty = null;
    var activeUnitType = null;
    var vacantUnits = [];
    var selectedUnit = null;
    var currentRequest = null;
    var unitLoadController = null;
    var requestInProgress = false;

    function setPageStatus(message, kind) {
      status.textContent = message || "";
      status.className = "rental-page-status" + (kind ? " is-" + kind : "");
    }

    function setUnitStatus(message, kind) {
      unitDialogStatus.textContent = message || "";
      unitDialogStatus.className = "rental-unit-dialog-status" + (kind ? " is-" + kind : "");
    }

    function requestJson(url, options) {
      return fetch(url, options || {}).then(function (response) {
        return response.json().catch(function () { return {}; }).then(function (data) {
          if (!response.ok) throw new Error(data.error || "The rental service could not complete your request.");
          return data;
        });
      });
    }

    function element(tag, className, text) {
      var node = document.createElement(tag);
      if (className) node.className = className;
      if (text != null) node.textContent = String(text);
      return node;
    }

    function formatPrice(value, currency) {
      if (value == null || !Number.isFinite(Number(value))) return "";
      return (currency || "KES") + " " + Number(value).toLocaleString("en-KE", { maximumFractionDigits: 0 });
    }

    function formatRange(min, max, currency) {
      if (min == null && max == null) return "Rent details unavailable";
      if (min == null) return "Up to " + formatPrice(max, currency);
      if (max == null || Number(min) === Number(max)) return formatPrice(min, currency);
      return formatPrice(min, currency) + " - " + formatPrice(max, currency);
    }

    function setEmptyResults(message) {
      resultList.replaceChildren(element("p", "rental-page-empty", message));
      resultsSection.hidden = false;
    }

    function renderResults(items) {
      properties = items;
      propertySection.hidden = true;
      resultList.replaceChildren();
      resultsSection.hidden = false;
      resultCount.textContent = items.length + (items.length === 1 ? " result" : " results") + (items.length >= 50 ? " (maximum shown per search)" : "");
      if (!items.length) {
        setEmptyResults("No available rentals matched your search within " + searchState.radius_km + " km. Return home to adjust your search preferences.");
        return;
      }

      items.forEach(function (property) {
        var card = element("article", "rental-page-result-card");
        var body = element("div", "rental-page-result-card-body");
        body.appendChild(element("h3", "", property.name || "Rental property"));
        body.appendChild(element("p", "rental-page-result-business", property.organization || "Property management"));
        var location = [property.address, Number.isFinite(Number(property.distance_km)) ? Number(property.distance_km).toFixed(1) + " km away" : ""].filter(Boolean).join(" | ");
        body.appendChild(element("p", "rental-page-result-address", location));
        body.appendChild(element("p", "rental-page-result-price", formatRange(property.rent_min, property.rent_max, property.rent_currency)));
        var actions = element("div", "rental-page-result-actions");
        var details = element("button", "btn btn-primary", "View property");
        details.type = "button";
        details.dataset.propertyId = String(property.id);
        actions.appendChild(details);
        body.appendChild(actions);
        card.appendChild(body);
        resultList.appendChild(card);
      });
    }

    function buildSearchUrl() {
      var url = new URL(root.dataset.nearbyUrl, window.location.href);
      url.searchParams.set("lat", String(searchState.lat));
      url.searchParams.set("lon", String(searchState.lon));
      url.searchParams.set("radius_km", String(searchState.radius_km));
      url.searchParams.set("sort_by", String(searchState.sort_by));
      url.searchParams.set("limit", "50");
      if (searchState.rent_min != null) url.searchParams.set("rent_min", String(searchState.rent_min));
      if (searchState.rent_max != null) url.searchParams.set("rent_max", String(searchState.rent_max));
      if (searchState.q) url.searchParams.set("q", String(searchState.q));
      if (Array.isArray(searchState.unit_types) && searchState.unit_types.length) {
        url.searchParams.set("unit_types", searchState.unit_types.join(","));
      }
      return url.toString();
    }

    function loadResults() {
      requestJson(buildSearchUrl(), { headers: { "Accept": "application/json" }, credentials: "same-origin" })
        .then(function (data) {
          var items = Array.isArray(data.items) ? data.items : [];
          renderResults(items);
          setPageStatus(items.length ? "Sorted by " + (searchState.sort_by === "rent_asc" ? "starting rent, low to high" : searchState.sort_by === "rent_desc" ? "starting rent, high to low" : "distance") + "." : "Search complete. No matching properties were found.", items.length ? "success" : "");
        })
        .catch(function (error) {
          setPageStatus(error.message || "Nearby rentals could not be loaded. Check your connection and try again.", "error");
          setEmptyResults("We couldn't load rental results. Reload this page to retry the search.");
        });
    }

    function addText(parent, tag, className, text) {
      var node = element(tag, className, text);
      parent.appendChild(node);
      return node;
    }

    function validCoordinates(latitude, longitude) {
      return latitude != null && longitude != null && Number.isFinite(Number(latitude)) && Number.isFinite(Number(longitude)) &&
        Number(latitude) >= -90 && Number(latitude) <= 90 && Number(longitude) >= -180 && Number(longitude) <= 180;
    }

    function imageUrl(value) {
      if (typeof value !== "string" || !value.trim()) return null;
      try {
        var url = new URL(value, window.location.origin);
        return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
      } catch (_) { return null; }
    }

    function propertyDetailUrl(propertyId) {
      return root.dataset.propertyUrlTemplate.replace(/\/0$/, "/" + encodeURIComponent(propertyId));
    }

    function showProperty(propertyId, trigger) {
      var item = properties.find(function (candidate) { return String(candidate.id) === String(propertyId); });
      if (!item) return;
      if (trigger) trigger.disabled = true;
      resultsSection.hidden = true;
      propertySection.hidden = false;
      propertyContent.replaceChildren();
      setPageStatus("Loading property details...");
      requestJson(propertyDetailUrl(propertyId), { headers: { "Accept": "application/json" }, credentials: "same-origin" })
        .then(function (data) {
          if (!data.property) throw new Error("Property details were not returned.");
          activeProperty = data.property;
          renderPropertyDetails(data.property, item);
          setPageStatus("Property details loaded.", "success");
          window.scrollTo({ top: 0, behavior: "smooth" });
        })
        .catch(function (error) {
          propertySection.hidden = true;
          resultsSection.hidden = false;
          setPageStatus(error.message || "Property details could not be loaded. Try again.", "error");
        })
        .finally(function () { if (trigger) trigger.disabled = false; });
    }

    function renderPropertyDetails(property, searchItem) {
      propertyContent.replaceChildren();
      var hero = element("div", "rental-property-hero");
      var photo = imageUrl(Array.isArray(property.images) ? property.images[0] : null);
      if (photo) {
        var image = element("img", "rental-property-image");
        image.src = photo;
        image.alt = "Photo of " + (property.name || "rental property");
        image.loading = "lazy";
        image.decoding = "async";
        image.onerror = function () { image.remove(); };
        hero.appendChild(image);
      }
      var overview = element("div", "rental-property-overview");
      overview.appendChild(element("span", "discovery-kicker", "Property details"));
      addText(overview, "h2", "", property.name || "Rental property");
      if (property.organization) addText(overview, "p", "rental-property-organization", property.organization);
      if (property.address) addText(overview, "p", "rental-property-address", property.address);
      var range = property.rent_range || {};
      addText(overview, "p", "rental-property-rent", formatRange(range.min, range.max, range.currency || "KES") + " / month");
      var count = Number(property.available_units_count || 0);
      addText(overview, "p", "rental-property-count", count + (count === 1 ? " vacant unit" : " vacant units") + " | " + Number(searchItem.distance_km).toFixed(1) + " km away");
      var directions = element("button", "btn btn-primary rental-directions-button", "Get Directions");
      directions.type = "button";
      directions.dataset.getDirections = "true";
      directions.disabled = !validCoordinates(property.latitude, property.longitude);
      if (directions.disabled) directions.textContent = "Directions unavailable";
      overview.appendChild(directions);
      hero.appendChild(overview);
      propertyContent.appendChild(hero);
      if (property.description) addText(propertyContent, "p", "rental-property-description", property.description);

      var title = addText(propertyContent, "h3", "rental-property-section-title", "Available units");
      title.id = "availableUnitTypesTitle";
      var groups = Array.isArray(property.unit_types) ? property.unit_types : [];
      if (!groups.length || count < 1) {
        addText(propertyContent, "p", "rental-page-empty", "No vacant units are listed right now.");
        return;
      }
      var groupGrid = element("div", "rental-property-unit-types");
      groups.forEach(function (group) {
        var name = group.unit_type || "Unit";
        if (group.bedrooms) name += " | " + group.bedrooms + (Number(group.bedrooms) === 1 ? " bedroom" : " bedrooms");
        var button = element("button", "rental-unit-type-card");
        button.type = "button";
        button.dataset.unitType = group.unit_type || "Unit";
        button.disabled = Number(group.available_count || 0) < 1;
        button.appendChild(element("strong", "", name));
        button.appendChild(element("span", "", group.available_count + " available | " + formatRange(group.rent_min, group.rent_max, range.currency || "KES")));
        groupGrid.appendChild(button);
      });
      propertyContent.appendChild(groupGrid);
    }

    function getUnitListUrl(propertyId, unitType) {
      var url = new URL(root.dataset.unitsUrlTemplate.replace(/\/properties\/0\/units$/, "/properties/" + encodeURIComponent(propertyId) + "/units"), window.location.href);
      url.searchParams.set("limit", "200");
      url.searchParams.set("offset", "0");
      if (unitType) url.searchParams.set("unit_type", unitType);
      return url.toString();
    }

    function openUnitDialog(unitType) {
      if (!activeProperty) return;
      activeUnitType = unitType;
      vacantUnits = [];
      selectedUnit = null;
      unitDialogTitle.textContent = unitType;
      unitList.hidden = false;
      selectedUnitSection.hidden = true;
      requestForm.hidden = true;
      requestStatusSection.hidden = true;
      unitList.replaceChildren();
      setUnitStatus("Fetching vacant units...");
      if (!unitDialog.open) unitDialog.showModal();
      if (unitLoadController) unitLoadController.abort();
      unitLoadController = new AbortController();
      requestJson(getUnitListUrl(activeProperty.id, unitType), {
        headers: { "Accept": "application/json" },
        credentials: "same-origin",
        signal: unitLoadController.signal
      }).then(function (data) {
        vacantUnits = Array.isArray(data.items) ? data.items : [];
        unitList.replaceChildren();
        if (!vacantUnits.length) {
          setUnitStatus("No vacant units remain in this category.");
          return;
        }
        setUnitStatus(vacantUnits.length + (vacantUnits.length === 1 ? " vacant unit" : " vacant units") + " found.");
        vacantUnits.forEach(function (unit, index) {
          var button = element("button", "rental-vacant-unit");
          button.type = "button";
          button.dataset.unitIndex = String(index);
          var copy = element("span", "");
          copy.appendChild(element("strong", "", unit.unit_number ? "Unit " + unit.unit_number : unit.unit_type || unitType));
          var details = [unit.unit_type || unitType, unit.bedrooms ? unit.bedrooms + " bedrooms" : "", unit.bathrooms ? unit.bathrooms + " bathrooms" : ""].filter(Boolean).join(" | ");
          copy.appendChild(element("span", "", details));
          button.append(copy, element("span", "rental-vacant-unit-arrow", ">"));
          unitList.appendChild(button);
        });
      }).catch(function (error) {
        if (error.name === "AbortError") return;
        unitList.replaceChildren();
        setUnitStatus(error.message || "Could not fetch vacant units. Try again.", "error");
      });
    }

    function showSelectedUnit(unit) {
      selectedUnit = unit;
      unitList.hidden = true;
      selectedUnitSection.hidden = false;
      requestForm.hidden = true;
      requestStatusSection.hidden = true;
      unitDialogTitle.textContent = unit.unit_number ? "Unit " + unit.unit_number : unit.unit_type || activeUnitType;
      selectedUnitContent.replaceChildren();
      addText(selectedUnitContent, "h3", "", unit.unit_number ? "Unit " + unit.unit_number : unit.unit_type || activeUnitType);
      var facts = [unit.unit_type || activeUnitType, unit.bedrooms ? unit.bedrooms + " bedrooms" : "", unit.bathrooms ? unit.bathrooms + " bathrooms" : ""].filter(Boolean).join(" | ");
      if (facts) addText(selectedUnitContent, "p", "", facts);
      addText(selectedUnitContent, "p", "rental-selected-unit-price", formatPrice(unit.rent, unit.currency || "KES") + " / month");
      setUnitStatus("Unit availability is checked again when you send your request.");
    }

    function showAvailabilityForm() {
      if (!selectedUnit) return;
      unitList.hidden = true;
      selectedUnitSection.hidden = true;
      requestStatusSection.hidden = true;
      requestForm.hidden = false;
      requestForm.reset();
      requestFormMessage.textContent = "";
      requestFormUnitSummary.textContent = (activeProperty.name || "Property") + " | " + (selectedUnit.unit_number ? "Unit " + selectedUnit.unit_number : selectedUnit.unit_type) + " | " + formatPrice(selectedUnit.rent, selectedUnit.currency || "KES") + " / month";
      unitDialogTitle.textContent = "Request availability";
      setUnitStatus("");
      requestForm.elements.full_name.focus();
    }

    function availabilityUrl(propertyId, unitId) {
      return root.dataset.availabilityUrlTemplate.replace(
        /\/properties\/0\/units\/unitplaceholder\/availability-requests$/,
        "/properties/" + encodeURIComponent(propertyId) + "/units/" + encodeURIComponent(unitId) + "/availability-requests"
      );
    }

    function statusUrl(token) {
      return root.dataset.statusUrlTemplate.replace(/tokenplaceholder$/, encodeURIComponent(token));
    }

    function readRecentRequest() {
      try {
        var stored = sessionStorage.getItem(REQUEST_KEY);
        return stored ? JSON.parse(stored) : null;
      } catch (_) { return null; }
    }

    function storeRecentRequest(value) {
      try { sessionStorage.setItem(REQUEST_KEY, JSON.stringify(value)); } catch (_) { /* The active dialog can still track this request. */ }
      recentRequestText.textContent = "Request sent for " + (value.unit_label || "your selected unit") + " at " + (value.property_name || "the property") + ".";
      recentRequestBox.hidden = false;
    }

    function displayStatus(data) {
      var labels = {
        requested: "Request sent",
        available: "Unit marked available",
        not_available: "Unit not available",
        cancelled: "Request cancelled",
        assigned: "Assignment complete"
      };
      requestStatusLabel.textContent = labels[data.status] || "Request status";
      requestStatusMessage.textContent = data.message || "Your request status was retrieved.";
      setUnitStatus("Status updated.");
    }

    function refreshRequestStatus() {
      if (!currentRequest || !currentRequest.tracking_token) return Promise.resolve();
      refreshRequestButton.disabled = true;
      refreshRequestButton.textContent = "Refreshing...";
      return requestJson(statusUrl(currentRequest.tracking_token), { headers: { "Accept": "application/json" }, credentials: "same-origin" })
        .then(displayStatus)
        .catch(function (error) { setUnitStatus(error.message || "Could not refresh this request.", "error"); })
        .finally(function () { refreshRequestButton.disabled = false; refreshRequestButton.textContent = "Refresh status"; });
    }

    function showTrackedRequest(request) {
      currentRequest = request;
      unitList.hidden = true;
      selectedUnitSection.hidden = true;
      requestForm.hidden = true;
      requestStatusSection.hidden = false;
      unitDialogTitle.textContent = "Availability request";
      requestStatusLabel.textContent = "Loading status...";
      requestStatusMessage.textContent = (request.unit_label || "Selected unit") + " at " + (request.property_name || "the property");
      setUnitStatus("");
      if (!unitDialog.open) unitDialog.showModal();
      refreshRequestStatus();
    }

    function openDirections() {
      var latitude = activeProperty && activeProperty.latitude;
      var longitude = activeProperty && activeProperty.longitude;
      if (!validCoordinates(latitude, longitude)) {
        setPageStatus("Directions are unavailable because this property has no valid location.", "error");
        return;
      }
      setPageStatus("Getting your current location for directions...");
      function navigate(origin) {
        var url = new URL("https://www.google.com/maps/dir/");
        url.searchParams.set("api", "1");
        if (origin && validCoordinates(origin.latitude, origin.longitude)) {
          url.searchParams.set("origin", origin.latitude + "," + origin.longitude);
        }
        url.searchParams.set("destination", latitude + "," + longitude);
        url.searchParams.set("travelmode", "driving");
        window.location.assign(url.toString());
      }
      if (!navigator.geolocation) { navigate(null); return; }
      navigator.geolocation.getCurrentPosition(function (position) {
        navigate({ latitude: position.coords.latitude, longitude: position.coords.longitude });
      }, function () {
        navigate(null);
      }, { enableHighAccuracy: false, maximumAge: 30000, timeout: 8000 });
    }

    function submitAvailabilityRequest(event) {
      event.preventDefault();
      if (!activeProperty || !selectedUnit || requestInProgress) return;
      var name = String(requestForm.elements.full_name.value || "").trim();
      var phone = String(requestForm.elements.phone.value || "").trim();
      var email = String(requestForm.elements.email.value || "").trim();
      var digits = phone.replace(/\D/g, "").length;
      if (!name || name.length > 150) { requestFormMessage.textContent = "Enter your full name."; requestForm.elements.full_name.focus(); return; }
      if (digits < 7 || digits > 15 || !/^[+0-9 ()-]+$/.test(phone)) { requestFormMessage.textContent = "Enter a valid phone number."; requestForm.elements.phone.focus(); return; }
      if (email.length > 120 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) { requestFormMessage.textContent = "Enter a valid email address."; requestForm.elements.email.focus(); return; }

      requestInProgress = true;
      submitRequestButton.disabled = true;
      submitRequestButton.textContent = "Sending request...";
      requestFormMessage.textContent = "";
      requestJson(availabilityUrl(activeProperty.id, selectedUnit.id), {
        method: "POST",
        headers: { "Accept": "application/json", "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ full_name: name, phone: phone, email: email })
      }).then(function (receipt) {
        currentRequest = {
          tracking_token: receipt.tracking_token,
          property_name: activeProperty.name,
          unit_label: selectedUnit.unit_number ? "Unit " + selectedUnit.unit_number : selectedUnit.unit_type
        };
        storeRecentRequest(currentRequest);
        requestForm.hidden = true;
        requestStatusSection.hidden = false;
        unitDialogTitle.textContent = "Availability request";
        requestStatusLabel.textContent = "Request sent";
        requestStatusMessage.textContent = receipt.message || "Your request was sent to the property.";
        setUnitStatus("The property team will review your request.");
        refreshRequestStatus();
      }).catch(function (error) {
        requestFormMessage.textContent = error.message || "Could not send request. Try again.";
        setUnitStatus("");
      }).finally(function () {
        requestInProgress = false;
        submitRequestButton.disabled = false;
        submitRequestButton.textContent = "Send availability request";
      });
    }

    document.addEventListener("click", function (event) {
      var propertyButton = event.target.closest("[data-property-id]");
      if (propertyButton) { showProperty(propertyButton.dataset.propertyId, propertyButton); return; }
      var unitTypeButton = event.target.closest("[data-unit-type]");
      if (unitTypeButton) { openUnitDialog(unitTypeButton.dataset.unitType); return; }
      var unitButton = event.target.closest("[data-unit-index]");
      if (unitButton) { showSelectedUnit(vacantUnits[Number(unitButton.dataset.unitIndex)]); return; }
      if (event.target.closest("[data-get-directions]")) { openDirections(); return; }
      if (event.target.closest("[data-close-units-dialog]")) { if (!requestInProgress) unitDialog.close(); return; }
      if (event.target === unitDialog) { if (!requestInProgress) unitDialog.close(); return; }
      if (event.target.closest("#rentalRequestAvailability")) { showAvailabilityForm(); return; }
      if (event.target.closest("#rentalBackToUnits")) {
        selectedUnitSection.hidden = true;
        unitList.hidden = false;
        unitDialogTitle.textContent = activeUnitType;
        setUnitStatus(vacantUnits.length + (vacantUnits.length === 1 ? " vacant unit found." : " vacant units found."));
        return;
      }
      if (event.target.closest("#rentalBackToSelectedUnit")) {
        requestForm.hidden = true;
        selectedUnitSection.hidden = false;
        unitDialogTitle.textContent = selectedUnit && selectedUnit.unit_number ? "Unit " + selectedUnit.unit_number : activeUnitType;
        return;
      }
      if (event.target.closest("#rentalRefreshAvailabilityStatus")) { refreshRequestStatus(); return; }
      if (event.target.closest("#rentalTrackLatest")) {
        var latest = readRecentRequest();
        if (latest) showTrackedRequest(latest);
        return;
      }
    });

    var backToResults = document.getElementById("rentalBackToResults");
    backToResults.addEventListener("click", function () {
      propertySection.hidden = true;
      resultsSection.hidden = false;
      setPageStatus("Showing nearby rental results.");
      window.scrollTo({ top: 0, behavior: "smooth" });
    });

    requestForm.addEventListener("submit", submitAvailabilityRequest);
    unitDialog.addEventListener("cancel", function (event) {
      if (requestInProgress) event.preventDefault();
    });
    unitDialog.addEventListener("close", function () {
      if (unitLoadController) unitLoadController.abort();
      unitLoadController = null;
      if (!requestInProgress) setUnitStatus("");
    });

    var recent = readRecentRequest();
    if (recent && recent.tracking_token) {
      recentRequestText.textContent = "Recent request: " + (recent.unit_label || "selected unit") + " at " + (recent.property_name || "property") + ".";
      recentRequestBox.hidden = false;
    }

    try {
      searchState = JSON.parse(sessionStorage.getItem(SEARCH_KEY) || "null");
    } catch (_) { searchState = null; }
    if (!searchState || !validCoordinates(searchState.lat, searchState.lon)) {
      resultsSection.hidden = true;
      setPageStatus("Your search has expired. Return to the homepage to start a new nearby rental search.", "error");
      return;
    }

    setPageStatus("Loading properties that match your search...");
    loadResults();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initializeRentalDiscovery, { once: true });
  } else {
    initializeRentalDiscovery();
  }
}());
