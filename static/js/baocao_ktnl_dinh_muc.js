/* Báo cáo KTNL, bước 2: hiện định mức tra được của từng dòng dưới bảng định mức. */
(function (root) {
    'use strict';

    var B = root.PltBaoCao;
    if (!B) return;

    var lan = 0;            // bỏ trả lời cũ khi đã có lần gọi mới hơn
    var cuoi = [];          // kết quả gần nhất, vẽ lại ngay khi biểu mẫu vẽ lại

    function so(v) {
        if (v === null || v === undefined) return '-';
        return Number(v).toLocaleString('vi-VN', { maximumFractionDigits: 2 });
    }

    function chu(d) {
        var out = 'Dòng ' + (d.i + 1) + ': SEC thực tế ' + so(d.sec) + '; định mức ' + so(d.dinh_muc)
            + (d.don_vi ? ' ' + d.don_vi : '');
        if (d.so_hieu) out += ' (' + d.so_hieu + (d.giai_doan ? ', giai đoạn ' + d.giai_doan : '') + ')';
        if (d.chenh_pct !== null && d.chenh_pct !== undefined) out += '; chênh ' + so(d.chenh_pct) + '%';
        out += '; ' + d.danh_gia + '.';
        if (d.thong_bao) out += ' ' + d.thong_bao;
        return out;
    }

    function ve() {
        var hop = document.querySelector('[data-bang="dinh_muc"]');
        if (!hop) return;
        var cu = hop.querySelector('[data-tra]');
        if (cu) cu.remove();
        if (!cuoi.length) return;
        var box = B.el('div', '', 'stack', cuoi.map(function (d) { return B.el('div', chu(d), 'hint'); }));
        box.dataset.tra = '1';
        box.setAttribute('aria-live', 'polite');
        hop.append(box);
    }

    async function tra() {
        var luot = ++lan;
        try {
            var d = await B.goi('/dinh-muc');
            if (!d || luot !== lan) return;
            cuoi = d.dong || [];
            ve();
        } catch (e) {
            if (luot !== lan) return;
            cuoi = [];
            ve();
        }
    }

    B.on('ho-so-da-ve', function () { ve(); tra(); });
    B.on('ho-so-da-luu', tra);
    B.on('doi-du-an', function () { lan++; cuoi = []; ve(); });
})(window);
