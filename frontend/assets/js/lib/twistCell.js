(function () {
  // 捻度格状态：归档批只读，改口只作影子笺展示，正式捻度不回填。
  function stateFor(lot, opts) {
    const o = opts || {};
    const archived = !!(lot && lot.archived) || !!o.readonly;
    const shadow = o.shadow || null;
    const officialCpm = lot && lot.target_twist_cpm != null ? Number(lot.target_twist_cpm) : null;
    return {
      archived: archived,
      readonly: archived,
      editable: !archived,
      officialCpm: officialCpm,
      officialText: officialCpm == null ? "—" : officialCpm + " cpm",
      shadowPending: !!shadow,
      shadowCpm: shadow ? Number(shadow.twist_cpm) : null,
      shadowVersion: shadow ? shadow.version : null,
      lockText: archived ? "已归档 · 捻度点只读" : "可改",
      inputDisabled: archived ? "disabled" : null,
    };
  }

  window.YarnTwistCell = { stateFor: stateFor };
})();
