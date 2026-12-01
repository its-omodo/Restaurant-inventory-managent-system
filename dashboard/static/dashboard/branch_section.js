(function () {
    function initializeSectionFields() {
        const sectionFields = document.querySelectorAll("select[data-sections-by-branch]");

        for (const section of sectionFields) {
            const form = section.closest("form");
            const branchName = section.dataset.branchField || "branch";
            const branch = form && form.elements.namedItem(branchName);
            if (!branch) {
                continue;
            }

            const sectionsByBranch = JSON.parse(section.dataset.sectionsByBranch || "{}");
            const selectBranchLabel = section.dataset.selectBranchLabel || "Select a branch first";
            const selectSectionLabel = section.dataset.selectSectionLabel || "Select a section";
            const noSectionsLabel = section.dataset.noSectionsLabel || "No sections available for this branch";

            function updateOptions(resetSelection) {
                const selectedValue = resetSelection ? "" : section.value;
                const branchSections = sectionsByBranch[branch.value] || [];

                section.replaceChildren();
                if (!branch.value || branchSections.length === 0) {
                    section.add(new Option(
                        branch.value ? noSectionsLabel : selectBranchLabel,
                        "",
                    ));
                    section.disabled = true;
                    return;
                }

                section.add(new Option(selectSectionLabel, ""));
                for (const [value, label] of branchSections) {
                    section.add(new Option(label, value));
                }

                section.disabled = false;
                if (branchSections.some(([value]) => value === selectedValue)) {
                    section.value = selectedValue;
                }
            }

            branch.addEventListener("change", () => updateOptions(true));
            updateOptions(false);
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initializeSectionFields);
    } else {
        initializeSectionFields();
    }
})();
