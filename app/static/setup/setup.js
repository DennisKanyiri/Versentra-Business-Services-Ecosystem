
/* =========================================================
   UOMS SETUP WIZARD
========================================================= */

const setupForm = document.getElementById("setupForm");

const nextBtn = document.getElementById("nextBtn");
const prevBtn = document.getElementById("prevBtn");
const submitBtn = document.getElementById("submitBtn");

const progress = document.getElementById("progress");
const currentStepDisplay = document.getElementById("currentStep");
const totalStepsDisplay = document.getElementById("totalSteps");

const reviewModal = document.getElementById("reviewModal");

let currentStep = 0;


/* =========================================================
   GET ACTIVE STEPS
=========================================================

   Return each setup step that has not been explicitly
   marked as skipped.
========================================================= */

function getActiveSteps() {

    if (!setupForm) {
        return [];
    }

    return Array.from(
        setupForm.querySelectorAll(".step")
    ).filter(step => !step.classList.contains("skip-step"));

}


/* =========================================================
   VALIDATE CURRENT STEP
========================================================= */

function validateCurrentStep() {
    const activeSteps = getActiveSteps();
    const step = activeSteps[currentStep];

    if (!step) {
        return true;
    }
    /*
     * Validate only fields belonging to the
     * currently visible step.
     */
    const fields = step.querySelectorAll(
            "input, select, textarea"
        );


    for (const field of fields) {
        if (field.disabled || field.type === "hidden") {
            continue;
        }


        if (!field.checkValidity()) {
            field.reportValidity();
            return false;
        }
    }

    return true;
}


/* =========================================================
   UPDATE STEP
========================================================= */

function updateStep() {

    const activeSteps = getActiveSteps();
    if (!activeSteps.length) {
        return;
    }


    /*
     * Keep currentStep within bounds.
     */
    if (currentStep < 0) {
        currentStep = 0;
    }

    if (currentStep >= activeSteps.length) {
        currentStep = activeSteps.length - 1;
    }


    /*
     * Hide all steps first.
     */
    setupForm.querySelectorAll(".step").forEach(step => {
            step.classList.remove("active");
        });


    /*
     * Show current active step.
     */

    const currentStepElement = activeSteps[currentStep];
    if (currentStepElement) {
        currentStepElement.classList.add(
            "active"
        );
    }

    /* -----------------------------------------------------
       PROGRESS
    ---------------------------------------------------- */
    const percentage = ((currentStep + 1) / activeSteps.length) * 100;

    if (progress) {
        progress.style.width = percentage + "%";
    }


    if (currentStepDisplay) {
        currentStepDisplay.textContent =  currentStep + 1;
    }


    if (totalStepsDisplay) {
        totalStepsDisplay.textContent = activeSteps.length;
    }


    /* -----------------------------------------------------
       PREVIOUS BUTTON
    ----------------------------------------------------- */

    if (prevBtn) {
        prevBtn.style.display = currentStep === 0 ? "none" : "flex";
    }


    /* -----------------------------------------------------
       NEXT / SUBMIT
    ----------------------------------------------------- */
    const isLastStep =  currentStep === activeSteps.length - 1;
    if (nextBtn) {
        nextBtn.style.display = isLastStep ? "none" : "flex";
    }


    if (submitBtn) {
        submitBtn.style.display = isLastStep ? "flex" : "none";
    }
}


/* =========================================================
   NEXT
========================================================= */

if (nextBtn) {
    nextBtn.addEventListener("click", () => {
            if (!validateCurrentStep()) {
                return;
            }

            const activeSteps = getActiveSteps();

            if (currentStep < activeSteps.length - 1) {
                currentStep++;
                updateStep();
            }
        }
    );

}


/* =========================================================
   PREVIOUS
========================================================= */

if (prevBtn) {
    prevBtn.addEventListener("click", () => {
            if (currentStep > 0) {
                currentStep--;
                updateStep();
            }
        }
    );
}


/* =========================================================
   REVIEW
========================================================= */

function reviewSetup() {

    if (!setupForm) {
        return;
    }


    /*
     * Validate only enabled fields.
     */

    const fields = setupForm.querySelectorAll("input, select, textarea");
    for (const field of fields) {
        if (field.disabled || field.type === "hidden") {
            continue;
        }


        if (!field.checkValidity()) {
            field.reportValidity();
            return;
        }
    }

    const body = document.getElementById("reviewBody");
    if (!body) {
        return;
    }

    const data = new FormData(setupForm);
    const handled = new Set();

    let html = "<table class='review_table'>";
    for (const [key, value] of data.entries()) {
        if (handled.has(key)) {
            continue;
        }

        handled.add(key);

        const values = data.getAll(key);


        /*
         * Ignore empty values.
         */
        const visibleValues = values.filter(value => String(value).trim() !== "");

        if (!visibleValues.length) {
            continue;
        }


        html += `
            <tr>
                <td>${formatName(key)}</td>
                <td>
                    ${visibleValues
                        .map(value =>
                            escapeHtml(value)
                        )
                        .join(", ")}
                </td>
            </tr>
        `;

    }


    html += "</table>";


    body.innerHTML = html;


    if (reviewModal) {

        reviewModal.classList.add("open");

        reviewModal.setAttribute("aria-hidden", "false");
    }
}


/* =========================================================
   CLOSE REVIEW
========================================================= */

function closeReview() {
    if (!reviewModal) {
        return;
    }

    reviewModal.classList.remove("open");
    reviewModal.setAttribute("aria-hidden", "true");
}


/* =========================================================
   FINAL SUBMISSION
========================================================= */
function submitSetup() {
    if (!setupForm) {
        return;
    }


    /*
     * Validate the complete form.
     */

    if (!setupForm.checkValidity()) {
        setupForm.reportValidity();
        return;
    }


    closeReview();
    /*
     * Native form submission.
     */
    setupForm.submit();
}


/* =========================================================
   FORMATTING
========================================================= */

function formatName(name) {
    return String(name)
        /*
         * Remove [] from array field names.
         */

        .replace(/\[\]/g, "")
        .replace(/_/g, " ")
        .replace(
            /\b\w/g,
            char => char.toUpperCase()
        );
}


/* =========================================================
   ESCAPE HTML
========================================================= */
function escapeHtml(value) {
    const div = document.createElement("div");
    div.textContent = String(value);
    return div.innerHTML;
}


/* =========================================================
   REVIEW MODAL — OUTSIDE CLICK
========================================================= */

if (reviewModal) {
    reviewModal.addEventListener("click",
        event => {if (event.target === reviewModal) {
                closeReview();
            }
        }
    );
}


/* =========================================================
   REVIEW MODAL — ESCAPE
========================================================= */
document.addEventListener( "keydown",
    event => {
        if (event.key !== "Escape") {
            return;
        }

        if (reviewModal && reviewModal.classList.contains("open")) {
            closeReview();
        }
    }
);


/* =========================================================
   INITIALIZE
========================================================= */
updateStep();
