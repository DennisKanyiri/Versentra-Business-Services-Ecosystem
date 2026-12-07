/*
 * UOMS — public home page client logic.
 * Everything lives inside initializeHome() so this file is safe to load
 * once as a normal page script, safe to re-run if the page is ever
 * re-initialized (e.g. inside an Electron/webview wrapper that keeps the
 * script around), and never pollutes the global namespace beyond this one
 * function name.
 *
 * This file does NOT perform authentication, password hashing, OTP
 * verification, or dashboard redirection logic itself — it only talks to
 * the existing POST / endpoint and reacts to the exact state strings the
 * Flask route returns (registered / otp_sent / verified / invalid / true /
 * false). The backend remains authoritative for every one of those
 * decisions.
 */

function initializeHome() {
  var root = document.body;
  if (!root || root.dataset.homeInitialized === "true") return;
  root.dataset.homeInitialized = "true";

  // -----------------------------------------------------------------------
  // SHARED HELPERS
  // -----------------------------------------------------------------------
  var $ = function (id) { return document.getElementById(id); };

  function postJSON(payload) {
    return fetch(window.location.pathname || "/", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        // Lightweight CSRF signal the backend checks on JSON actions — see
        // the revised Flask route's docstring. A cross-site <form> cannot
        // set this header without a CORS preflight the browser blocks for
        // a same-origin-only endpoint.
        "X-Requested-With": "XMLHttpRequest",
      },
      body: JSON.stringify(payload),
    }).then(function (res) {
      return res.json().then(function (data) {
        return { ok: res.ok, data: data };
      });
    });
  }

  function showMessage(el, text, kind) {
    if (!el) return;
    el.textContent = text;
    el.className = "form-message" + (kind ? " " + kind : "");
    el.hidden = false;
  }
  function hideMessage(el) {
    if (!el) return;
    el.hidden = true;
    el.textContent = "";
  }
  function setButtonLoading(btn, loading) {
    if (!btn) return;
    var label = btn.querySelector(".btn-label");
    var spinner = btn.querySelector(".btn-spinner");
    btn.disabled = loading;
    if (spinner) spinner.hidden = !loading;
    if (label) label.style.opacity = loading ? "0.6" : "1";
  }

  // -----------------------------------------------------------------------
  // MODAL MANAGEMENT
  // Explicit open/closed state tracked here (not inferred from CSS), with
  // a scroll lock, overlay click-to-close, ESC-to-close, and focus
  // restored to whichever element triggered the open.
  // -----------------------------------------------------------------------
  var openModalState = null; // { overlay, modal, trigger }
  var scrollLockCount = 0;

  function lockScroll() {
    scrollLockCount++;
    document.documentElement.style.overflow = "hidden";
  }
  function unlockScroll() {
    scrollLockCount = Math.max(0, scrollLockCount - 1);
    if (scrollLockCount === 0) document.documentElement.style.overflow = "";
  }

  function openModal(overlay, modal, trigger) {
    if (openModalState) closeModal(openModalState.overlay, openModalState.modal, false);
    overlay.hidden = false;
    modal.hidden = false;
    lockScroll();
    openModalState = { overlay: overlay, modal: modal, trigger: trigger || document.activeElement };
    var firstField = modal.querySelector("input, button:not(.modal-close)");
    if (firstField) firstField.focus();
  }

  function closeModal(overlay, modal, restoreFocus) {
    // Never leave a focused element inside a subtree we're about to hide —
    // blur before hiding so the browser doesn't end up with focus "inside"
    // a hidden element.
    if (modal.contains(document.activeElement)) document.activeElement.blur();
    overlay.hidden = true;
    modal.hidden = true;
    unlockScroll();
    var trigger = restoreFocus === false ? null : (openModalState && openModalState.trigger);
    if (openModalState && openModalState.overlay === overlay) openModalState = null;
    if (trigger && typeof trigger.focus === "function") trigger.focus();
  }

  // -----------------------------------------------------------------------
  // LOGIN MODAL
  // -----------------------------------------------------------------------
  var loginOverlay = $("loginOverlay");
  var loginModal = $("loginModal");
  var loginForm = $("loginForm");
  var loginMessage = $("loginMessage");
  var loginSubmit = $("loginSubmit");

  function openLogin(trigger) {
    hideMessage(loginMessage);
    openModal(loginOverlay, loginModal, trigger);
  }
  function closeLogin() {
    closeModal(loginOverlay, loginModal);
  }

  if (loginForm) {
    loginForm.addEventListener("submit", function (e) {
      e.preventDefault();
      hideMessage(loginMessage);

      var email = $("loginEmail").value.trim();
      var password = $("loginPassword").value;
      if (!email || !password) {
        showMessage(loginMessage, "Enter your email and password.", "error");
        return;
      }

      setButtonLoading(loginSubmit, true);
      postJSON({
        action: "login",
        email: email,
        password: password
      })
        .then(function (result) {
          var state = result.data && result.data.state;
          if (state === true) {
            showMessage(loginMessage, "Signing you in…", "success");
            window.location.assign("/dashboard");
          } else {
            showMessage(loginMessage, "Incorrect email or password.", "error");
            setButtonLoading(loginSubmit, false);
          }
        })
        .catch(function () {
          showMessage(loginMessage, "Something went wrong. Please try again.", "error");
          setButtonLoading(loginSubmit, false);
        });
    });
  }

  // -----------------------------------------------------------------------
  // REGISTRATION MODAL — 3-step flow: email -> otp -> password
  // -----------------------------------------------------------------------
  var registerOverlay = $("registerOverlay");
  var registerModal = $("registerModal");
  var registerSub = $("registerSub");
  var registerSwitchLine = $("registerSwitchLine");
  var stepDots = document.querySelectorAll("#registerSteps .step-dot");

  var emailForm = $("registerEmailForm");
  var emailInput = $("registerEmail");
  var emailMessage = $("registerEmailMessage");
  var emailSubmit = $("registerEmailSubmit");

  var otpForm = $("registerOtpForm");
  var otpEmailLabel = $("registerOtpEmail");
  var otpInput = $("registerOtp");
  var otpMessage = $("registerOtpMessage");
  var otpSubmit = $("registerOtpSubmit");
  var resendBtn = $("resendOtpBtn");

  var passwordForm = $("registerPasswordForm");
  var passwordInput = $("registerPassword");
  var passwordConfirmInput = $("registerPasswordConfirm");
  var passwordMessage = $("registerPasswordMessage");
  var passwordSubmit = $("registerPasswordSubmit");

  var registrationEmail = "";

  function showRegStep(stepName) {
    [emailForm, otpForm, passwordForm].forEach(function (form) {
      if (!form) return;
      form.hidden = form.dataset.step !== stepName;
    });
    var order = ["email", "otp", "password"];
    stepDots.forEach(function (dot) {
      var dotStep = dot.dataset.step;
      dot.classList.toggle("active", dotStep === stepName);
      dot.classList.toggle("done", order.indexOf(dotStep) < order.indexOf(stepName));
    });
    if (registerSwitchLine) registerSwitchLine.hidden = stepName !== "email";
    if (stepName === "email") registerSub.textContent = "1 month free. No commitment.";
    if (stepName === "otp") registerSub.textContent = "Check your inbox for a 6-digit code.";
    if (stepName === "password") registerSub.textContent = "Almost there — secure your account.";
  }

  function openRegister(trigger) {
    hideMessage(emailMessage);
    hideMessage(otpMessage);
    hideMessage(passwordMessage);
    showRegStep("email");
    openModal(registerOverlay, registerModal, trigger);
    if (emailInput) emailInput.focus();
  }
  function closeRegister() {
    closeModal(registerOverlay, registerModal);
  }

  // Step 1: email -> register action
  if (emailForm) {
    emailForm.addEventListener("submit", function (e) {
      e.preventDefault();
      hideMessage(emailMessage);

      var email = emailInput.value.trim();
      if (!email || email.indexOf("@") === -1) {
        showMessage(emailMessage, "Enter a valid email address.", "error");
        return;
      }

      setButtonLoading(emailSubmit, true);
      postJSON({ action: "register", email: email })
        .then(function (result) {
          setButtonLoading(emailSubmit, false);
          var state = result.data && result.data.state;

          if (state === "registered") {
            hideMessage(emailMessage);
            showMessage(
              emailMessage,
              "An account with this email already exists. Sign in instead.",
              "info"
            );
            var switchBtn = document.createElement("button");
            switchBtn.type = "button";
            switchBtn.className = "link-action";
            switchBtn.textContent = "Sign in →";
            switchBtn.style.display = "block";
            switchBtn.style.marginTop = "8px";
            switchBtn.addEventListener("click", function () {
              $("loginEmail").value = email;
              closeRegister();
              openLogin();
            });
            emailMessage.appendChild(switchBtn);
          } else if (state === "otp_sent") {
            registrationEmail = email;
            otpEmailLabel.textContent = email;
            otpInput.value = "";
            hideMessage(otpMessage);
            showRegStep("otp");
            otpInput.focus();
          } else if (state === "delivery_unavailable") {
            showMessage(
              emailMessage,
              "We couldn't send the verification email. Please try again later.",
              "error"
            );
          } else {
            showMessage(emailMessage, "Something went wrong. Please try again.", "error");
          }
        })
        .catch(function () {
          setButtonLoading(emailSubmit, false);
          showMessage(emailMessage, "Something went wrong. Please try again.", "error");
        });
    });
  }

  // Step 2: OTP -> otp_validate action
  function submitOtp() {
    hideMessage(otpMessage);
    var otp = otpInput.value.trim();
    if (!otp || otp.length < 6) {
      showMessage(otpMessage, "Enter the 6-digit code.", "error");
      return;
    }

    setButtonLoading(otpSubmit, true);
    postJSON({ action: "otp_validate", email: registrationEmail, otp: otp })
      .then(function (result) {
        setButtonLoading(otpSubmit, false);
        var state = result.data && result.data.state;

        if (state === "verified") {
          showMessage(otpMessage, "Email verified. Continue to create your account.", "success");
          setTimeout(function () {
            hideMessage(otpMessage);
            showRegStep("password");
            passwordInput.focus();
          }, 500);
        } else {
          showMessage(otpMessage, "The verification code is incorrect or expired.", "error");
        }
      })
      .catch(function () {
        setButtonLoading(otpSubmit, false);
        showMessage(otpMessage, "Something went wrong. Please try again.", "error");
      });
  }
  if (otpForm) otpForm.addEventListener("submit", function (e) { e.preventDefault(); submitOtp(); });

  if (resendBtn) {
    resendBtn.addEventListener("click", function () {
      if (!registrationEmail) return;
      hideMessage(otpMessage);
      resendBtn.disabled = true;
      postJSON({ action: "register", email: registrationEmail })
        .then(function (result) {
          var state = result.data && result.data.state;
          if (state === "otp_sent") {
            showMessage(otpMessage, "A new code has been sent.", "success");
          } else {
            showMessage(otpMessage, "Unable to resend right now. Please try again shortly.", "error");
          }
        })
        .catch(function () {
          showMessage(otpMessage, "Unable to resend right now. Please try again shortly.", "error");
        })
        .then(function () {
          setTimeout(function () { resendBtn.disabled = false; }, 10000);
        });
    });
  }

  // Step 3: password -> REAL form submit (not fetch). This is the only
  // step that performs a classic full-page POST, because the backend's
  // non-JSON branch is what finalizes registration (checks
  // session.email_verified, hashes the password, and redirects to
  // setup.reg_config). Replicating that redirect via fetch would just
  // retrieve the redirected HTML without navigating the browser, so a
  // real form submission is the correct and simplest approach here.
  if (passwordForm) {
    passwordForm.addEventListener("submit", function (e) {
      hideMessage(passwordMessage);
      var pw = passwordInput.value;
      var pwConfirm = passwordConfirmInput.value;

      if (pw.length < 8) {
        e.preventDefault();
        showMessage(passwordMessage, "Password must be at least 8 characters.", "error");
        return;
      }
      if (pw !== pwConfirm) {
        e.preventDefault();
        showMessage(passwordMessage, "Passwords do not match.", "error");
        return;
      }
      // Validation passed — let the browser submit the form normally.
      setButtonLoading(passwordSubmit, true);
    });
  }

  // -----------------------------------------------------------------------
  // GLOBAL MODAL TRIGGERS (data-action attributes throughout the page)
  // -----------------------------------------------------------------------
  document.addEventListener("click", function (e) {
    var openLoginTrigger = e.target.closest('[data-action="open-login"]');
    if (openLoginTrigger) { e.preventDefault(); openLogin(openLoginTrigger); return; }

    var openRegisterTrigger = e.target.closest('[data-action="open-register"]');
    if (openRegisterTrigger) { e.preventDefault(); openRegister(openRegisterTrigger); return; }

    if (e.target.closest('[data-action="close-login"]')) { closeLogin(); return; }
    if (e.target.closest('[data-action="close-register"]')) { closeRegister(); return; }

    if (e.target.closest('[data-action="switch-to-register"]')) { closeLogin(); openRegister(); return; }
    if (e.target.closest('[data-action="switch-to-login"]')) { closeRegister(); openLogin(); return; }

    if (e.target === loginOverlay) { closeLogin(); return; }
    if (e.target === registerOverlay) { closeRegister(); return; }
  });

  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || !openModalState) return;
    if (openModalState.modal === loginModal) closeLogin();
    else if (openModalState.modal === registerModal) closeRegister();
  });

  // -----------------------------------------------------------------------
  // MOBILE NAV
  // -----------------------------------------------------------------------
  var menuToggle = $("menuToggle");
  var mobileNav = $("mobileNav");
  if (menuToggle && mobileNav) {
    menuToggle.addEventListener("click", function () {
      var isOpen = mobileNav.classList.toggle("is-open");
      mobileNav.hidden = !isOpen;
      menuToggle.setAttribute("aria-expanded", String(isOpen));
    });
    Array.prototype.forEach.call(mobileNav.querySelectorAll("a"), function (link) {
      link.addEventListener("click", function () {
        mobileNav.classList.remove("is-open");
        mobileNav.hidden = true;
        menuToggle.setAttribute("aria-expanded", "false");
      });
    });
  }

  // -----------------------------------------------------------------------
  // PUBLIC RENTAL SEARCH PREFERENCES
  // Search coordinates and filters move through tab-scoped session storage;
  // they never appear in the results page URL or browser history.
  // -----------------------------------------------------------------------
  var discoveryDialog = $("rentalDiscoveryDialog");
  var rentalSearchForm = $("rentalSearchForm");
  var rentalStatus = $("rentalDiscoveryStatus");
  var rentalDistanceSelect = $("rentalDistanceSelect");
  var rentalSortSelect = $("rentalSortSelect");
  var rentalUnitTypes = $("rentalUnitTypes");
  var rentalFilters = null;
  var rentalFiltersPromise = null;
  var rentalSearchSequence = 0;

  function setRentalStatus(message, kind) {
    if (!rentalStatus) return;
    rentalStatus.textContent = message || "";
    rentalStatus.className = "rental-discovery-status" + (kind ? " is-" + kind : "");
  }

  function fetchRentalJson(url, options) {
    return fetch(url, options || {}).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) throw new Error(data.error || "The rental service could not complete your request.");
        return data;
      });
    });
  }

  function appendOption(select, value, label) {
    var option = document.createElement("option");
    option.value = String(value);
    option.textContent = label;
    select.appendChild(option);
  }

  function loadRentalFilters() {
    if (rentalFilters) return Promise.resolve(rentalFilters);
    if (rentalFiltersPromise) return rentalFiltersPromise;
    rentalFiltersPromise = fetchRentalJson(discoveryDialog.dataset.filtersUrl, {
      headers: { "Accept": "application/json" },
      credentials: "same-origin"
    }).then(function (data) {
      rentalFilters = data;
      rentalDistanceSelect.replaceChildren();
      (data.distance_options_km || [data.default_distance_km || data.max_distance_km || 10]).forEach(function (distance) {
        appendOption(rentalDistanceSelect, distance, distance + " km");
      });
      rentalDistanceSelect.value = String(data.default_distance_km || data.max_distance_km || 10);
      rentalSortSelect.replaceChildren();
      (data.sort_options || [{ value: "distance", label: "Nearest" }]).forEach(function (sort) {
        appendOption(rentalSortSelect, sort.value, sort.label);
      });
      rentalUnitTypes.replaceChildren();
      (data.unit_types || []).forEach(function (unitType, index) {
        var label = document.createElement("label");
        var input = document.createElement("input");
        input.type = "checkbox";
        input.name = "unit_types";
        input.value = unitType;
        input.id = "rental-unit-type-" + index;
        label.htmlFor = input.id;
        label.append(input, document.createTextNode(unitType));
        rentalUnitTypes.appendChild(label);
      });
      var minInput = rentalSearchForm.elements.rent_min;
      var maxInput = rentalSearchForm.elements.rent_max;
      if (data.rent_range) {
        if (data.rent_range.min != null) minInput.placeholder = "From " + Number(data.rent_range.min).toLocaleString();
        if (data.rent_range.max != null) maxInput.placeholder = "Up to " + Number(data.rent_range.max).toLocaleString();
      }
      setRentalStatus("Choose any filters, then search using your current location.");
      return data;
    }).catch(function (error) {
      rentalFiltersPromise = null;
      setRentalStatus(error.message || "Search options could not be loaded. Try again.", "error");
      throw error;
    });
    return rentalFiltersPromise;
  }

  function openRentalDiscovery() {
    if (!discoveryDialog || discoveryDialog.open) return;
    discoveryDialog.showModal();
    setRentalStatus("Loading current search options...");
    loadRentalFilters().catch(function () {});
  }

  function closeRentalDiscovery() {
    rentalSearchSequence++;
    if (discoveryDialog && discoveryDialog.open) discoveryDialog.close();
  }

  document.addEventListener("click", function (event) {
    if (event.target.closest("[data-discovery-open]")) { openRentalDiscovery(); return; }
    if (event.target.closest("[data-discovery-close]")) closeRentalDiscovery();
  });

  if (discoveryDialog) {
    discoveryDialog.addEventListener("click", function (event) {
      if (event.target === discoveryDialog) closeRentalDiscovery();
    });
    discoveryDialog.addEventListener("close", function () {
      rentalSearchSequence++;
      var submit = rentalSearchForm.querySelector("[type=submit]");
      submit.disabled = false;
      submit.textContent = "Use my location and search";
    });
  }

  function searchNearbyRentals() {
    if (!navigator.geolocation) {
      setRentalStatus(window.isSecureContext === false
        ? "Location search requires a secure HTTPS connection. Open this page over HTTPS and try again."
        : "This browser cannot provide your location. Try a browser that supports location access.", "error");
      return;
    }
    var formData = new FormData(rentalSearchForm);
    var minText = String(formData.get("rent_min") || "").trim();
    var maxText = String(formData.get("rent_max") || "").trim();
    var minRent = minText ? Number(minText) : null;
    var maxRent = maxText ? Number(maxText) : null;
    if ((minText && (!Number.isFinite(minRent) || minRent < 0)) || (maxText && (!Number.isFinite(maxRent) || maxRent < 0))) {
      setRentalStatus("Enter valid non-negative rent amounts.", "error");
      return;
    }
    if (minRent != null && maxRent != null && minRent > maxRent) {
      setRentalStatus("Minimum rent must not exceed maximum rent.", "error");
      return;
    }

    var submit = rentalSearchForm.querySelector("[type=submit]");
    submit.disabled = true;
    submit.textContent = "Getting your location...";
    setRentalStatus("Allow location access in your browser to search nearby rentals.");
    var sequence = ++rentalSearchSequence;

    navigator.geolocation.getCurrentPosition(function (position) {
      if (sequence !== rentalSearchSequence || !discoveryDialog.open) return;
      var latitude = position.coords.latitude;
      var longitude = position.coords.longitude;
      if (!Number.isFinite(latitude) || !Number.isFinite(longitude) || Math.abs(latitude) > 90 || Math.abs(longitude) > 180) {
        submit.disabled = false;
        submit.textContent = "Use my location and search";
        setRentalStatus("The browser returned invalid location coordinates. Try searching again.", "error");
        return;
      }
      var state = {
        lat: latitude,
        lon: longitude,
        radius_km: Number(formData.get("radius_km") || 10),
        sort_by: String(formData.get("sort_by") || "distance"),
        limit: 50,
        rent_min: minRent,
        rent_max: maxRent,
        q: String(formData.get("q") || "").trim(),
        unit_types: formData.getAll("unit_types")
      };
      try {
        sessionStorage.setItem("versentra:public-rental-search", JSON.stringify(state));
        window.location.assign(discoveryDialog.dataset.resultsUrl);
      } catch (_) {
        submit.disabled = false;
        submit.textContent = "Use my location and search";
        setRentalStatus("Your browser blocked temporary search storage. Enable site storage and try again.", "error");
      }
    }, function (error) {
      if (sequence !== rentalSearchSequence || !discoveryDialog.open) return;
      submit.disabled = false;
      submit.textContent = "Use my location and search";
      var message = error.code === 1
        ? "Location permission was denied. Allow location access in your browser settings, then try again."
        : error.code === 2
          ? "Your current location is unavailable. Check that location services are enabled and try again."
          : "We couldn't get your location in time. Try again when you have a clearer GPS or network signal.";
      setRentalStatus(message, "error");
    }, { enableHighAccuracy: false, maximumAge: 30000, timeout: 12000 });
  }

  if (rentalSearchForm) rentalSearchForm.addEventListener("submit", function (event) {
    event.preventDefault();
    searchNearbyRentals();
  });

  if (new URLSearchParams(window.location.search).get("rental_search") === "1") {
    openRentalDiscovery();
  }

  // -----------------------------------------------------------------------
  // SCROLL REVEAL — respects prefers-reduced-motion by doing nothing (the
  // CSS already shows everything at full opacity in that case).
  // -----------------------------------------------------------------------
  var prefersReducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var revealEls = document.querySelectorAll(".reveal");
  if (!prefersReducedMotion && "IntersectionObserver" in window) {
    var observer = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.12, rootMargin: "0px 0px -40px 0px" }
    );
    Array.prototype.forEach.call(revealEls, function (el) { observer.observe(el); });
  } else {
    Array.prototype.forEach.call(revealEls, function (el) { el.classList.add("is-visible"); });
  }
}

document.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-download-key]");

    if (!button) {
        return;
    }

    const key = button.dataset.downloadKey;

    if (!key) {
        return;
    }

    const originalText = button.textContent;

    try {
        button.disabled = true;
        button.textContent = "Preparing...";

        const response = await fetch(
            `/download/${encodeURIComponent(key)}`
        );

        if (!response.ok) {
            throw new Error(`Download failed: ${response.status}`);
        }

        const blob = await response.blob();

        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");

        link.href = url;

        // Browser gets the filename from the response normally,
        // but setting download is still useful.
        link.download = "";

        document.body.appendChild(link);
        link.click();
        link.remove();

        URL.revokeObjectURL(url);

    } catch (error) {
        console.error("Download failed:", error);
        alert("The requested file could not be downloaded.");
    } finally {
        button.disabled = false;
        button.textContent = originalText;
    }
});

document.addEventListener("DOMContentLoaded", initializeHome);
