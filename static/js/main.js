/*
 * 全站交互脚本：
 * 1. 删除确认模态框（按钮通过 data-delete-url / data-delete-text 声明）
 * 2. Flash 提示自动消失
 * 3. 数据看板 Chart.js 图表渲染（数据来自服务端内嵌 JSON，失败时给出友好提示）
 */
(function () {
    "use strict";

    /* ---------- 1. 删除确认 ---------- */
    var confirmModalEl = document.getElementById("confirmDeleteModal");
    if (confirmModalEl) {
        var confirmModal = new bootstrap.Modal(confirmModalEl);
        var confirmForm = document.getElementById("confirmDeleteForm");
        var confirmText = document.getElementById("confirmDeleteText");

        // 暴露给内联 onclick 使用
        window.askDelete = function (btn) {
            confirmForm.setAttribute("action", btn.getAttribute("data-delete-url"));
            confirmText.textContent = btn.getAttribute("data-delete-text") ||
                "确定要删除这条记录吗？该操作不可撤销。";
            confirmModal.show();
        };
    }

    /* ---------- 2. Flash 自动消失 ---------- */
    document.querySelectorAll("#flashArea .alert").forEach(function (alertEl) {
        setTimeout(function () {
            if (window.bootstrap && bootstrap.Alert) {
                bootstrap.Alert.getOrCreateInstance(alertEl).close();
            }
        }, 5000);
    });

    /* ---------- 3. 看板图表 ---------- */
    var dataEl = document.getElementById("chart-data");
    if (!dataEl) { return; }

    // 图表数据缺失或 Chart.js 未加载时的兜底提示
    function showFallback(canvasId, message) {
        var canvas = document.getElementById(canvasId);
        if (!canvas) { return; }
        var box = canvas.closest(".chart-box") || canvas.parentElement;
        var div = document.createElement("div");
        div.className = "chart-fallback";
        div.textContent = message;
        box.replaceChildren(div);
    }

    if (typeof Chart === "undefined") {
        showFallback("trendChart", "图表组件加载失败，请刷新页面重试。");
        showFallback("barChart", "图表组件加载失败，请刷新页面重试。");
        return;
    }

    var chartData;
    try {
        chartData = JSON.parse(dataEl.textContent);
    } catch (e) {
        showFallback("trendChart", "图表数据解析失败，请刷新页面。");
        showFallback("barChart", "图表数据解析失败，请刷新页面。");
        return;
    }

    // 金额格式化：tooltip 与坐标轴统一带单位
    function makeTooltip(unit) {
        return {
            callbacks: {
                label: function (ctx) {
                    var v = ctx.parsed.y;
                    if (v === null || v === undefined) { return ctx.dataset.label || ""; }
                    return (ctx.dataset.label ? ctx.dataset.label + "：" : "") +
                        Number(v).toFixed(2) + " " + (unit || "元");
                }
            }
        };
    }

    Chart.defaults.font.family = '"PingFang SC", "Microsoft YaHei", "Noto Sans SC", sans-serif';
    Chart.defaults.color = "#64748b";

    // 折线图：近 30 天每日均价 + 基准价参考线（不夸张平滑，直接连线）
    var trend = chartData.trend || {};
    if (document.getElementById("trendChart")) {
        if (!trend.days || trend.days.length === 0) {
            showFallback("trendChart", "该商品近 30 天暂无记录，暂无可绘制数据。");
        } else {
            var ctx = document.getElementById("trendChart").getContext("2d");
            var grad = ctx.createLinearGradient(0, 0, 0, 300);
            grad.addColorStop(0, "rgba(37, 99, 235, .18)");
            grad.addColorStop(1, "rgba(37, 99, 235, 0)");
            var datasets = [{
                label: "每日均价",
                data: trend.avg_prices,
                borderColor: "#2563eb",
                backgroundColor: grad,
                fill: true,
                tension: 0,          // 不做夸张平滑，忠实反映每日变化
                pointRadius: 3,
                pointHoverRadius: 6,
                borderWidth: 2
            }];
            if (trend.normal_price !== null && trend.normal_price !== undefined) {
                datasets.push({
                    label: "基准价",
                    data: trend.days.map(function () { return trend.normal_price; }),
                    borderColor: "#f59e0b",
                    borderDash: [6, 5],
                    pointRadius: 0,
                    borderWidth: 1.8,
                    fill: false
                });
            }
            new Chart(ctx, {
                type: "line",
                data: { labels: trend.days, datasets: datasets },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: { mode: "index", intersect: false },
                    plugins: {
                        legend: { position: "top", labels: { usePointStyle: true } },
                        tooltip: makeTooltip(trend.unit || "元")
                    },
                    scales: {
                        x: {
                            ticks: { maxTicksLimit: 8, maxRotation: 0 },
                            grid: { display: false }
                        },
                        y: {
                            ticks: { callback: function (v) { return Number(v).toFixed(2); } },
                            title: { display: true, text: "元" }
                        }
                    }
                }
            });
        }
    }

    // 柱状图：各商品近 30 天均价 vs 基准价，高于基准的品类用浅橙强调
    var bars = chartData.bars || [];
    if (document.getElementById("barChart")) {
        if (bars.length === 0 || bars.every(function (b) { return b.avg === null; })) {
            showFallback("barChart", "近 30 天暂无记录，暂无可绘制数据。");
        } else {
            new Chart(document.getElementById("barChart").getContext("2d"), {
                type: "bar",
                data: {
                    labels: bars.map(function (b) { return b.name; }),
                    datasets: [{
                        label: "近30天均价",
                        data: bars.map(function (b) { return b.avg; }),
                        backgroundColor: bars.map(function (b) {
                            return b.highlight ? "rgba(251, 146, 60, .85)" : "rgba(37, 99, 235, .8)";
                        }),
                        borderRadius: 6,
                        maxBarThickness: 34
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            callbacks: {
                                label: function (ctx) {
                                    var b = bars[ctx.dataIndex];
                                    var lines = ["近30天均价：" + Number(b.avg).toFixed(2) + " " + b.unit,
                                        "基准价：" + Number(b.normal).toFixed(2) + " " + b.unit];
                                    if (b.highlight) {
                                        lines.push("均价高于基准价 " +
                                            ((b.avg - b.normal) / b.normal * 100).toFixed(1) + "%");
                                    }
                                    return lines;
                                }
                            }
                        }
                    },
                    scales: {
                        x: { grid: { display: false }, ticks: { font: { size: 11 } } },
                        y: {
                            ticks: { callback: function (v) { return Number(v).toFixed(1); } },
                            title: { display: true, text: "元" }
                        }
                    }
                }
            });
        }
    }
})();
