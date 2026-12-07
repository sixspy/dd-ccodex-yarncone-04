(function () {
  const STATUS_LABEL = {
    queued: "待排缸",
    dyeing: "染色中",
    dyed: "染毕",
    wound: "已络筒",
    finished: "成品",
    shipped: "已出库",
  };

  window.MasterDetailBench = {
    data() {
      return {
        lots: [],
        selectedId: null,
        detail: null,
        timeline: [],
        twistState: null,
        twistDraft: "",
        twistMsg: "",
        search: "",
        err: "",
        loading: false,
      };
    },
    computed: {
      twistCell() {
        if (!this.detail) return null;
        return YarnTwistCell.stateFor(this.detail.lot, {
          shadow: this.twistState && this.twistState.shadow,
        });
      },
      filteredLots() {
        const q = this.search.trim().toLowerCase();
        if (!q) return this.lots;
        return this.lots.filter(
          (l) =>
            l.lot_code.toLowerCase().includes(q) ||
            (l.color_name && l.color_name.toLowerCase().includes(q))
        );
      },
    },
    methods: {
      statusText(s) {
        return STATUS_LABEL[s] || s;
      },
      async refreshList() {
        this.loading = true;
        this.err = "";
        try {
          const res = await YarnApi.listCones();
          this.lots = res.items || [];
          if (!this.selectedId && this.lots.length) {
            await this.selectLot(this.lots[0].id);
          }
        } catch (e) {
          this.err = e.message;
        } finally {
          this.loading = false;
        }
      },
      async selectLot(id) {
        this.selectedId = id;
        this.err = "";
        this.twistMsg = "";
        try {
          const [d, t, s] = await Promise.all([
            YarnApi.getCone(id),
            YarnApi.getTimeline(id),
            YarnApi.getTwistState(id),
          ]);
          this.detail = d;
          this.timeline = (t.events || []).slice().reverse();
          this.twistState = s;
          this.twistDraft = "";
        } catch (e) {
          this.err = e.message;
        }
      },
      async saveTwist() {
        this.err = "";
        this.twistMsg = "";
        const val = Number(this.twistDraft);
        if (!val || val <= 0) {
          this.err = "捻度须为正数";
          return;
        }
        try {
          const r = await YarnApi.patchTwist(
            this.selectedId,
            val,
            this.twistState && this.twistState.shadow
              ? this.twistState.shadow.version
              : null
          );
          this.twistMsg = r.shadow
            ? "归档批：改口已入影子笺，正式捻度保持 " + r.official_twist_cpm + " cpm"
            : "正式捻度已改为 " + r.official_twist_cpm + " cpm";
          this.twistDraft = "";
          await this.selectLot(this.selectedId);
        } catch (e) {
          this.err = e.message;
        }
      },
      moistureClass(pct) {
        return pct > 7.5 ? "badge badge-warn" : "badge";
      },
      isArchived(lot) {
        return !!(lot && lot.archived);
      },
    },
    mounted() {
      this.refreshList();
    },
    template: `
      <div class="master-detail">
        <section class="panel">
          <div class="panel-head">纱批列表</div>
          <div style="padding:10px 12px;border-bottom:1px solid var(--cream-200)">
            <input v-model="search" placeholder="批号 / 色号" style="width:100%;padding:8px;border-radius:8px;border:1px solid var(--cream-200)" />
          </div>
          <ul class="lot-list">
            <li v-for="lot in filteredLots" :key="lot.id"
                :class="{ selected: lot.id === selectedId }"
                @click="selectLot(lot.id)">
              <div class="lot-code">{{ lot.lot_code }}
                <span class="badge" v-if="isArchived(lot)">已归档</span></div>
              <div class="lot-meta">{{ lot.color_name }} · {{ statusText(lot.status) }}</div>
            </li>
          </ul>
        </section>
        <section class="panel" v-if="detail">
          <div class="panel-head">批详情与染程时间线</div>
          <div class="detail-grid">
            <div class="detail-card">
              <h3>{{ detail.lot.lot_code }} — {{ detail.lot.color_name }}</h3>
              <div class="kv">
                <span class="k">混纺</span><span>{{ detail.lot.fiber_blend }}</span>
                <span class="k">状态</span><span>{{ statusText(detail.lot.status) }}</span>
                <span class="k">目标捻度</span>
                <span>
                  {{ detail.lot.target_twist_cpm }} cpm
                  <span class="badge" v-if="twistCell && twistCell.archived">已归档 · 只读</span>
                </span>
                <span class="k">改口笺</span>
                <span>
                  <span v-if="twistCell && twistCell.shadowPending">
                    影子 {{ twistCell.shadowCpm }} cpm（v{{ twistCell.shadowVersion }}，未升正）
                  </span>
                  <span v-else>无</span>
                </span>
                <span class="k">含水</span>
                <span><span :class="moistureClass(detail.lot.moisture_pct)">{{ detail.lot.moisture_pct }}%</span></span>
                <span class="k">染缸</span><span>{{ detail.lot.vat_code || '—' }}</span>
                <span class="k">络筒闸门</span>
                <span>{{ detail.winding_gate.allowed ? '可上络筒' : detail.winding_gate.reason }}</span>
              </div>
              <p class="err" v-if="err">{{ err }}</p>
              <div class="twist-editor" v-if="twistCell">
                <input
                  v-model="twistDraft"
                  type="number"
                  min="1"
                  placeholder="改捻度 cpm"
                  :disabled="!twistCell.editable"
                  :readonly="twistCell.readonly"
                />
                <button class="btn btn-primary" :disabled="!twistCell.editable" @click="saveTwist">
                  改捻度
                </button>
                <span class="lot-meta">{{ twistCell.lockText }}</span>
                <span style="color:var(--ok)" v-if="twistMsg">{{ twistMsg }}</span>
              </div>
            </div>
            <div>
              <div class="panel-head" style="border-radius:8px 8px 0 0">垂直时间线</div>
              <ol class="timeline" style="padding:16px 16px 16px 32px;max-height:420px;overflow:auto">
                <li v-for="ev in timeline" :key="ev.id">
                  <div class="time">{{ ev.occurred_at }}</div>
                  <div class="title">{{ ev.title }}</div>
                  <div>{{ ev.detail }}</div>
                  <div class="lot-meta">{{ ev.event_kind }} · {{ ev.actor }}</div>
                </li>
              </ol>
            </div>
          </div>
        </section>
        <section class="panel" v-else>
          <div class="panel-head">请选择左侧纱批</div>
        </section>
      </div>
    `,
  };
})();