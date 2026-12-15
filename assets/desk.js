const $ = id => document.getElementById(id);
const esc = x => String(x ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const num = n => n == null ? "—" : Number(n).toLocaleString("zh-CN", {minimumFractionDigits:2, maximumFractionDigits:2});
const pct = n => n == null ? "—" : (n>0 ? "+" : "") + num(n) + "%";
const tone = n => n > 0 ? "rise" : n < 0 ? "fall" : "";
const tabs = {
  overview:["账户总览","M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z"],
  stocks:["主板选股池","M4 19V5m0 14h17M7 14l4-5 4 3 6-8"],
  simulation:["模拟交易","M5 5h15v15H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2l12-2v3m4 6h-7v5h7z"],
  review:["回访中心","M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v6l4 2"],
  model:["策略说明","M4 3h13l3 3v15H4zM8 9h8M8 13h8M8 17h5"]
};
for (const el of document.querySelectorAll(".workspace-tab")) {
  el.insertAdjacentHTML("afterbegin",'<svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="'+tabs[el.dataset.view][1]+'"/></svg>');
}
export function setPageTitle(view){ $("pageName").textContent=tabs[view]?.[0] || "账户总览"; }

function chart(trades) {
  let value=0;
  const points=[...trades].reverse().filter(t=>t.type==="sell").map(t=>[t.tradeDate,value+=Number(t.realizedPnl)]);
  if (!points.length) return '<p class="muted">尚无平仓记录</p>';
  const min=Math.min(0,...points.map(p=>p[1])), max=Math.max(0,...points.map(p=>p[1]));
  const x=i=>14+i*572/points.length, y=v=>14+(max-v)*127/(max-min||1);
  const line=[[null,0],...points].map((p,i)=>x(i)+","+y(p[1])).join(" ");
  const ticks=[0,1,2,3].map(i=>'<path d="M14 '+(14+i*42.33)+'h572" stroke="#e5ebf5" stroke-dasharray="4 4"/>').join("");
  const dots=points.map(([d,v],i)=>`<circle cx="${x(i+1)}" cy="${y(v)}" r="${i===points.length-1?4:2.3}" fill="#4468e7"><title>${esc(d)} · ${num(v)} 元</title></circle>`).join("");
  return `<div class="plot-head"><span>累计已实现盈亏 · 按平仓顺序</span><b>${num(value)} 元</b></div>
    <svg class="curve" role="img" aria-label="累计已实现盈亏，含旧版异常成交，共 ${points.length} 笔" viewBox="0 0 600 155" preserveAspectRatio="none">
    <defs><linearGradient id="area" x2="0" y2="1"><stop stop-color="#547aef" stop-opacity=".26"/><stop offset="1" stop-color="#547aef" stop-opacity=".02"/></linearGradient></defs>
    ${ticks}<polygon points="14,145 ${line} 586,145" fill="url(#area)"/>
    <polyline points="${line}" fill="none" stroke="#4468e7" stroke-width="2.6" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>${dots}</svg>
    <div class="axis"><span>${esc(points[0][0])}</span><span>${points.length} 笔平仓</span><span>${esc(points.at(-1)[0])}</span></div>`;
}

function fills(row) {
  return (row.recent || []).map(t => `<div class="fill-line">
    <strong>${esc(t.name)} · ${t.type==="buy"?"买入":"卖出"} ${Number(t.quantity)} 股 × ${num(t.price)}</strong>
    <span>${esc(t.at?.slice(0,10))} · ${esc(t.reason)}</span>
    <span>信号 ${esc(t.signalAt?.slice(11,19))} → 报价 ${esc(t.quoteAt)} → 记账 ${esc(t.at?.slice(11,19))}</span>
  </div>`).join("");
}

function comparison(lab) {
  if (!lab?.rows?.length) return '<section class="sheet">等待首个有效对照快照</section>';
  const bench = Object.entries(lab.benchmarks||{}).map(([k,v])=>esc(k)+" "+pct(v)).join("　");
  return `<section class="sheet compare">
    <div class="desk-head"><h2>策略对照</h2><span>各 10 万元 · ${esc(lab.start.slice(0,10))} 起</span></div>
    <div class="compare-row labels"><span>独立账户</span><span>总资产 / 元</span><span>累计收益</span><span>最大回撤</span><span>胜率</span><span>盈亏比</span><span>平仓</span></div>
    ${lab.rows.map(r=>`<details data-account="${esc(r.key)}"><summary class="compare-row"><span><i>${esc(r.key)}</i>${esc(r.name)}</span>
      <span>${num(r.equity)}</span><strong class="${tone(r.return_pct)}">${pct(r.return_pct)}</strong><span>${num(r.max_drawdown_pct)}%</span>
      <span>${r.win_pct==null?"—":num(r.win_pct)+"%"}</span><span>${num(r.payoff)}</span><span>${r.closed} 笔</span></summary>
      <div class="account-info">持仓 · ${esc(r.names.join("、")||"空仓")}　 本轮信号 · ${r.signals}　 累计费用 · ${num(r.fees)} 元　 胜率 · ${r.win_pct==null?"暂无平仓":num(r.win_pct)+"%"}　 平仓 · ${r.closed} 笔　 盈亏比 · ${num(r.payoff)}<br>最大回撤 · ${num(r.max_drawdown_pct)}%　 近 20 日 · ${pct(r.return_20)}　 近 60 日 · ${pct(r.return_60)}${fills(r)}</div></details>`).join("")}
    <div class="compare-note">${bench || "基准行情暂缺"}　 ·　${lab.rs_count} 只候选参与强度排名　 ·　${lab.sectors} 个行业　 ·　点开账户查看持仓和费用</div>
    <p class="test-progress">E / F 反馈验证　${esc(lab.feedback_review || "等待收盘数据")}</p>
  </section>`;
}

export function renderDesk(data, portfolio) {
  const env=data.universe_scan?.market_environment||{}, source=data.source_status||{};
  const trades=data.cloud_simulation?.trades||[];
  const up=env.advancers||0,down=env.decliners||0, ratio=100*up/(up+down||1);
  const stamp=String(data.generated_at||"").slice(5,16).replace("T"," ");
  $("quoteStamp").textContent="主板行情 "+data.as_of_date.slice(5)+" · 更新 "+stamp;
  const alert=$("dataAlert");
  alert.hidden=!source.fallback&&!source.degraded;
  alert.textContent=source.fallback?"行情刷新失败 · 展示上次有效数据，模拟成交与学习已暂停":
    "部分数据源降级 · "+String(source.warnings?.[0]||"详见策略说明").split(/[：:]/)[0].slice(0,64);
  const open=[...$("desk").querySelectorAll("details[open]")].map(d=>d.dataset.account);
  const missing=portfolio.positions.some(p=>!data.holdings?.[p.code]?.live_quote_price && !data.stocks?.some(s=>s.code===p.code && s.live_quote_date===data.as_of_date));
  const ret=missing?null:portfolio.totalReturnPct;
  $("desk").innerHTML=`<div class="desk-grid">
    <article class="sheet equity"><div class="desk-head"><h2>原账户资产 <small>元</small></h2><span class="scope">模拟交易</span></div>
    <div class="money">${num(missing?null:portfolio.totalAssets)} <b class="${tone(ret)}">${pct(ret)}</b></div>
    <div class="balance">可用资金 <b>${num(data.cloud_simulation?.cash)}</b>　持仓市值 <b>${num(missing?null:portfolio.marketValue)}</b></div>
    ${chart(trades)}<p class="caveat">${missing?"持仓报价缺失，资产估值暂停。":""}含旧版异常成交，曲线不含浮动盈亏。</p></article>
    <section class="side-stack">
      <article class="sheet breadth"><div class="desk-head"><h2>主板广度</h2><span>${esc(env.label||"待更新")}</span></div>
      <div class="breadth-nums"><b class="rise">涨 ${up}</b><b class="fall">跌 ${down}</b></div>
      <div class="split"><div style="width:${ratio}%"></div></div>
      <div class="axis"><span>筛选 ${env.mainboard_count||0} 只</span><span>涨幅中位数 ${pct(env.median_pct_chg)}</span></div></article>
      <article class="sheet holdings"><div class="desk-head"><h2>当前持仓</h2><button id="openTrades">交易明细 ↗</button></div>
        ${portfolio.positions.map(p=>`<div class="holding-line"><div><b>${esc(p.name)}</b><small>${esc(p.code)} · ${p.quantity} 股</small></div>
        <div><b class="${tone(p.unrealizedPct)}">${missing?"待报价":pct(p.unrealizedPct)}</b><small>浮动盈亏 ${missing?"—":num(p.unrealized)}</small></div></div>`).join("")||'<p class="muted">当前空仓，等待合适信号。</p>'}
      </article>
    </section></div>${comparison(data.strategy_comparison)}`;
  for (const d of $("desk").querySelectorAll("details")) d.open=open.includes(d.dataset.account);
  $("openTrades").onclick=()=>document.querySelector('[data-view="simulation"]').click();
}
