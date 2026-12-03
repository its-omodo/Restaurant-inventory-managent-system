(function () {
    const role = document.getElementById("id_role");
    const branches = document.getElementById("id_branches");
    if (!role || !branches) {
        return;
    }

    const branchRoles = new Set(["RGM", "SS"]);
    const branchField = branches.closest(".form-row") || branches.parentElement;

    function updateBranchVisibility() {
        branchField.hidden = !branchRoles.has(role.value);
    }

    role.addEventListener("change", updateBranchVisibility);
    updateBranchVisibility();
})();
