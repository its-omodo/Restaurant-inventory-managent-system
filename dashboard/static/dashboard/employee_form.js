(function () {
    const branch = document.getElementById("id_branch");
    const position = document.getElementById("id_position");
    const assignment = document.getElementById("id_section_assignment");

    if (!branch || !position || !assignment) {
        return;
    }

    const sectionsByBranch = JSON.parse(assignment.dataset.sectionsByBranch || "{}");
    const eligiblePositions = new Set(
        (assignment.dataset.eligiblePositions || "").split("|"),
    );
    const bothLabel = assignment.dataset.bothOptionLabel || "Both (Chicken and Pizza)";
    const selectBranchLabel = assignment.dataset.selectBranchLabel || "Select a branch first";
    const selectSectionLabel = assignment.dataset.selectSectionLabel || "Select a section";
    const noSectionsLabel = assignment.dataset.noSectionsLabel || "No sections available for this branch";

    function updateSectionOptions(resetSelection) {
        const selectedValue = resetSelection ? "" : assignment.value;
        const branchSections = sectionsByBranch[branch.value] || [];
        const eligible = eligiblePositions.has(position.value.trim().toLowerCase());

        assignment.replaceChildren();
        if (!branch.value || branchSections.length === 0) {
            assignment.add(new Option(
                branch.value ? noSectionsLabel : selectBranchLabel,
                "",
            ));
            assignment.disabled = true;
            return;
        }

        assignment.add(new Option(selectSectionLabel, ""));
        for (const [value, label] of branchSections) {
            assignment.add(new Option(label, value));
        }

        const sectionNames = new Set(branchSections.map(([value]) => value));
        if (
            eligible
            && sectionNames.has("CHICKEN")
            && sectionNames.has("PIZZA")
        ) {
            assignment.add(new Option(bothLabel, "BOTH"));
        }

        assignment.disabled = false;
        if (
            selectedValue === "BOTH"
            && eligible
            && sectionNames.has("CHICKEN")
            && sectionNames.has("PIZZA")
        ) {
            assignment.value = selectedValue;
        } else if (sectionNames.has(selectedValue)) {
            assignment.value = selectedValue;
        }
    }

    branch.addEventListener("change", () => updateSectionOptions(true));
    position.addEventListener("change", () => updateSectionOptions(false));
    updateSectionOptions(false);
})();
