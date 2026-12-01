(function () {
    const position = document.getElementById("id_position");
    const assignment = document.getElementById("id_section_assignment");

    if (!position || !assignment) {
        return;
    }

    const eligiblePositions = new Set(
        (assignment.dataset.eligiblePositions || "").split("|"),
    );
    const bothLabel = assignment.dataset.bothOptionLabel || "Both (Chicken and Pizza)";

    function updateBothOption() {
        const eligible = eligiblePositions.has(position.value.trim().toLowerCase());
        let bothOption = assignment.querySelector('option[value="BOTH"]');

        if (eligible && !bothOption) {
            bothOption = new Option(bothLabel, "BOTH");
            assignment.add(bothOption);
        } else if (!eligible && bothOption) {
            if (assignment.value === "BOTH") {
                assignment.value = "";
            }
            bothOption.remove();
        }
    }

    position.addEventListener("input", updateBothOption);
    position.addEventListener("change", updateBothOption);
    updateBothOption();
})();
