
(() => {
  const $ = (s, root=document) => root.querySelector(s);
  const app = $("#app");
  const page = document.body.dataset.page || "dashboard";
  const money = n => new Intl.NumberFormat(MONEYX_CONFIG.LOCALE, {style:"currency",currency:MONEYX_CONFIG.CURRENCY,maximumFractionDigits:2}).format(Number(n || 0));
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const initials = s => String(s || "MX").trim().split(/\s+/).slice(0,2).map(x=>x[0]).join("").toUpperCase();
  let currentUser = null, activeGroup = null, groups = [];

  function toast(message, type="info") {
    const box = $("#toast"); if (!box) return;
    box.textContent = message; box.className = `toast show ${type}`;
    clearTimeout(toast.timer); toast.timer = setTimeout(()=>box.className="toast", 4200);
  }
  function setTheme(theme) {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("moneyx_theme", theme);
    const btn = $("#theme-toggle");
    if (btn) { btn.textContent = theme === "dark" ? "☼" : "◐"; btn.setAttribute("aria-label", theme === "dark" ? "Switch to light theme" : "Switch to dark theme"); }
  }
  setTheme(localStorage.getItem("moneyx_theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));

  const nav = [
    ["dashboard","Overview","index.html","◫"],["groups","My groups","groups.html","▦"],
    ["expenses","Expenses","expenses.html","↗"],["savings","Savings","savings.html","◈"],
    ["reports","Reports","reports.html","▤"]
  ];
  function shell(content, title="Overview") {
    app.innerHTML = `
      <div class="app-shell">
        <aside class="sidebar" id="sidebar">
          <a class="brand" href="index.html"><img src="assets/moneyx-logo.svg" alt=""><span>Money<span class="brand-x">X</span><small>Save Together. Spend Smarter.</small></span></a>
          <div class="workspace-label">WORKSPACE</div>
          <nav class="side-nav">${nav.map(([key,label,url,icon])=>`<a class="${page===key?"active":""}" href="${url}"><span class="nav-icon">${icon}</span>${label}</a>`).join("")}</nav>
          <div class="sidebar-bottom"><div class="help-card"><span class="help-mark">MX</span><strong>Money, together.</strong><p>Keep every contribution and expense in view.</p></div><a class="side-link ${page==="settings"?"active":""}" href="settings.html"><span class="nav-icon">⚙</span>Settings</a><button class="side-link logout-btn" id="logout"><span class="nav-icon">↪</span>Sign out</button></div>
        </aside>
        <main class="main-area">
          <header class="topbar"><button class="mobile-menu" id="mobile-menu" aria-label="Open navigation">☰</button><div class="crumb">MoneyX <span>/</span> ${esc(title)}</div>
            <div class="top-actions"><select id="group-select" class="group-select" aria-label="Active group"><option value="">Select group</option>${groups.map(g=>`<option value="${esc(g.id)}" ${activeGroup && String(activeGroup.id)===String(g.id)?"selected":""}>${esc(g.name)}</option>`).join("")}</select>
            <button class="icon-button" id="theme-toggle" aria-label="Toggle theme">◐</button><a class="avatar" href="settings.html" title="Profile">${esc(initials(currentUser?.full_name || currentUser?.name))}</a></div>
          </header>
          <section class="page-content">${content}</section>
        </main>
      </div><div id="toast" class="toast" role="status" aria-live="polite"></div>`;
    $("#theme-toggle").addEventListener("click",()=>setTheme(document.documentElement.dataset.theme==="dark"?"light":"dark"));
    $("#mobile-menu").addEventListener("click",()=>$("#sidebar").classList.toggle("open"));
    $("#group-select").addEventListener("change",e=>{activeGroup=groups.find(g=>String(g.id)===e.target.value)||null; if(activeGroup)sessionStorage.setItem("moneyx_group",activeGroup.id); renderPage();});
    $("#logout").addEventListener("click", async()=>{try{await MoneyXAPI.auth.logout();}catch(e){toast(e.message,"error");return;}sessionStorage.clear();location.href="login.html";});
  }
  async function ensureAuth() {
    try { const session=await MoneyXAPI.auth.me(); currentUser=session.user; sessionStorage.setItem("moneyx_user", JSON.stringify({name:currentUser.full_name})); }
    catch(e){ if(!["login","register","forgot","reset","verify"].includes(page)){location.href="login.html";} throw e; }
  }
  async function loadGroups() {
    try { const data=await MoneyXAPI.groups.list(); groups=Array.isArray(data)?data:(data.items||data.groups||[]); const saved=sessionStorage.getItem("moneyx_group"); activeGroup=groups.find(g=>String(g.id)===String(saved))||groups[0]||null; if(activeGroup)sessionStorage.setItem("moneyx_group",activeGroup.id); }
    catch(e){groups=[];activeGroup=null;throw e;}
  }
  function pageTitle(){return ({dashboard:"Overview",groups:"My groups","group-details":"Group details",expenses:"Expenses",savings:"Savings",reports:"Reports",settings:"Settings"})[page]||"Overview";}
  function pageHeading(kicker,title,desc,action=""){return `<div class="page-heading"><div><div class="eyebrow">${kicker}</div><h1>${title}</h1><p>${desc}</p></div>${action}</div>`;}
  function empty(title,desc){return `<div class="empty-state"><div class="empty-symbol">MX</div><h3>${title}</h3><p>${desc}</p></div>`;}
  function tableExpenses(items) {
    if(!items?.length)return empty("No expenses yet","Expenses added to this group will appear here.");
    return `<div class="table-wrap"><table><thead><tr><th>Expense</th><th>Added by</th><th>Source</th><th>Date</th><th class="right">Amount</th></tr></thead><tbody>${items.map(x=>`<tr><td><div class="expense-title"><span class="category-dot"></span><span><strong>${esc(x.description||x.title||x.category||"Expense")}</strong><small>${esc(x.category||"Other")}</small></span></div></td><td>${esc(x.user_full_name||x.user_name||x.created_by_name||"Member")}</td><td><span class="pill">${esc(x.payment_source||x.source||"Monthly budget")}</span></td><td>${esc((x.expense_date||x.date||x.created_at||"").toString().slice(0,10)||"—")}</td><td class="right amount-negative">−${money(x.amount)}</td></tr>`).join("")}</tbody></table></div>`;
  }
  async function renderDashboard() {
    if(!activeGroup){shell(pageHeading("YOUR MONEY, IN ONE PLACE","A better way to save together","Create a group or join a friend to start managing money.")+`<div class="empty-hero"><div class="hero-orbit">MX</div><h2>Your shared money space starts here.</h2><p>Create a group and invite the people you want to save with.</p><a class="button primary" href="groups.html">Set up a group</a></div>`);return;}
    const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0,10);
    const monthStart = `${today.slice(0,8)}01`;
    shell(`<div class="ambient-line"></div>${pageHeading("GROUP OVERVIEW",`Good to see you, ${esc(currentUser?.full_name||currentUser?.name||"there")}.`,`Here is the latest from ${esc(activeGroup.name)}.`,`<div class="button-row"><button class="button secondary" id="add-money-open">＋ Add money</button><a class="button primary" href="expenses.html#add">＋ Add expense</a></div>`)}<div id="dash-data"><div class="loading-grid">${[1,2,3,4].map(()=>'<div class="skeleton"></div>').join("")}</div></div>
      <dialog id="add-money-dialog" aria-labelledby="add-money-title" style="border:1px solid var(--line);border-radius:16px;background:var(--surface);color:var(--text);padding:24px;width:min(440px,calc(100vw - 32px));box-shadow:var(--shadow)">
        <div class="panel-heading"><div><span class="eyebrow">SHARED MONTHLY BUDGET</span><h2 id="add-money-title">Add money</h2></div><button class="icon-button" id="add-money-close" type="button" aria-label="Close">×</button></div>
        <p class="muted">Your contribution will be added to ${esc(activeGroup.name)}'s current monthly budget.</p>
        <form id="add-money-form" style="display:grid;gap:14px">
          <label>Amount<input name="amount" type="number" inputmode="decimal" min="0.01" step="0.01" required placeholder="0.00"></label>
          <label>Description <span class="muted">(optional)</span><input name="note" maxlength="255" placeholder="e.g. Monthly contribution"></label>
          <label>Contribution date<input name="contribution_date" type="date" min="${monthStart}" max="${today}" value="${today}" required></label>
          <input name="idempotency_key" type="hidden" value="${crypto.randomUUID()}">
          <button class="button primary full" type="submit">Add money</button>
        </form>
      </dialog>`);
    const contributionDialog = $("#add-money-dialog");
    $("#add-money-open").addEventListener("click",()=>contributionDialog.showModal());
    $("#add-money-close").addEventListener("click",()=>contributionDialog.close());
    $("#add-money-form").addEventListener("submit",async e=>{
      e.preventDefault();
      const form=e.currentTarget, button=form.querySelector('button[type="submit"]'), fields=new FormData(form);
      button.disabled=true;button.textContent="Saving…";
      try{
        await MoneyXAPI.createContribution(activeGroup.id,{
          amount:fields.get("amount"),
          note:fields.get("note").trim()||null,
          contribution_date:fields.get("contribution_date"),
          idempotency_key:fields.get("idempotency_key")
        });
        contributionDialog.close();
        await renderDashboard();
        toast("Contribution added to the shared budget.","success");
      }catch(err){
        toast(err.message,"error");
        button.disabled=false;button.textContent="Add money";
      }
    });
    try {
      const d = await MoneyXAPI.dashboard(activeGroup.id);
      const expenses = Array.isArray(d.recent_expenses) ? d.recent_expenses : [];
      const budget=d.total_monthly_budget??d.monthly_budget??d.budget?.total??0, spent=d.total_monthly_expenses??d.total_expenses??d.expenses_total??d.budget?.spent??0, remaining=d.remaining_monthly_budget??d.remaining_budget??d.budget?.remaining??(budget-spent), savings=d.total_group_savings??d.total_savings??0;
      const members=d.individual_savings_breakdown||d.members||d.savings_breakdown||[];
      const contributions=d.individual_contributions||[];
      const myContribution=contributions.find(member=>String(member.user_id)===String(currentUser?.id))?.total_contributed||0;
      const contributionTotals=new Map(contributions.map(member=>[String(member.user_id),member.total_contributed]));
      const otherContributions=(d.members||[]).filter(member=>String(member.user_id)!==String(currentUser?.id)).map(member=>({...member,total_contributed:contributionTotals.get(String(member.user_id))||0}));
      $("#dash-data").innerHTML=`<div class="metric-grid">
        <article class="metric-card metric-featured"><div class="metric-top"><span>TOTAL CONTRIBUTIONS</span><span class="metric-glyph">↗</span></div><div class="metric-value">${money(budget)}</div><div class="metric-foot"><span>Shared group pool</span><span class="tiny-status">Current month</span></div></article>
        <article class="metric-card"><div class="metric-top"><span>TOTAL EXPENSES</span><span class="metric-glyph">−</span></div><div class="metric-value">${money(spent)}</div><div class="metric-foot">Recorded group spending</div></article>
        <article class="metric-card"><div class="metric-top"><span>REMAINING</span><span class="metric-glyph">⌁</span></div><div class="metric-value">${money(remaining)}</div><div class="metric-foot"><span class="positive-text">${budget?Math.max(0,Math.round(remaining/budget*100)):0}%</span> of budget left</div></article>
        <article class="metric-card"><div class="metric-top"><span>MY CONTRIBUTION</span><span class="metric-glyph">＋</span></div><div class="metric-value">${money(myContribution)}</div><div class="metric-foot">Your contribution this month</div></article></div>
        <div class="content-grid"><section class="panel spending-panel"><div class="panel-heading"><div><span class="eyebrow">ACTIVITY</span><h2>Recent expenses</h2></div><a href="expenses.html" class="text-link">View all →</a></div>${tableExpenses(expenses.slice(0,6))}</section>
        <section class="panel member-panel"><div class="panel-heading"><div><span class="eyebrow">SAVINGS</span><h2>Member balances</h2></div><a href="savings.html" class="text-link">Details →</a></div>${members.length?members.map(m=>`<div class="member-row"><div class="member-avatar">${esc(initials(m.full_name||m.name))}</div><div class="member-info"><strong>${esc(m.full_name||m.name||"Member")}</strong><small>Individual savings</small></div><b>${money(m.savings_balance??m.balance??m.savings)}</b></div>`).join(""):empty("Savings breakdown unavailable","The API has not returned member savings data.")}<div class="savings-total"><span>Total group savings</span><strong>${money(savings)}</strong></div></section></div>
        <section class="panel contribution-panel"><div class="panel-heading"><div><span class="eyebrow">THIS MONTH</span><h2>Other members' contributions</h2></div></div>${otherContributions.length?otherContributions.map(member=>`<div class="member-row"><div class="member-avatar">${esc(initials(member.full_name))}</div><div class="member-info"><strong>${esc(member.full_name||"Member")}</strong><small>Shared budget contribution</small></div><b>${money(member.total_contributed)}</b></div>`).join(""):empty("No other contributions yet","Contributions from your group members will appear here.")}</section>`;
    } catch(e){$("#dash-data").innerHTML=`<div class="notice error">${esc(e.message)}</div>`;}
  }
  async function renderGroups() {
    shell(`${pageHeading("YOUR CIRCLES","My groups","Keep each group's budget, expenses and savings separate.",`<button class="button primary" id="create-group-open">＋ Create group</button>`)}
    <div class="split-panels"><section class="panel form-panel"><span class="eyebrow">NEW SPACE</span><h2>Create a group</h2><p>Start a shared money space and invite your friends.</p><form id="create-group-form"><label>Group name<input name="name" required maxlength="80" placeholder="e.g. Flatmates"></label><label>Description <span class="muted">(optional)</span><input name="description" maxlength="180" placeholder="What are you saving for?"></label><button class="button primary full">Create group</button></form></section><section class="panel form-panel"><span class="eyebrow">JOIN A SPACE</span><h2>Have an invitation?</h2><p>Enter the code shared by a group member.</p><form id="join-group-form"><label>Invitation code<input name="code" required autocomplete="off" placeholder="Enter invitation code"></label><button class="button secondary full">Join group</button></form></section></div>
    <div class="section-title"><div><span class="eyebrow">YOUR WORKSPACES</span><h2>All groups</h2></div></div><div class="group-grid">${groups.length?groups.map(g=>`<a class="group-card" href="group-details.html?id=${encodeURIComponent(g.id)}"><div class="group-mark">${esc(initials(g.name))}</div><div><h3>${esc(g.name)}</h3><p>${esc(g.description||"Shared MoneyX group")}</p></div><span class="group-arrow">↗</span></a>`).join(""):empty("No groups yet","Create a group or join one with an invitation code.")}</div>`);
    $("#create-group-form").addEventListener("submit",async e=>{e.preventDefault();const f=new FormData(e.target);try{await MoneyXAPI.groups.create({name:f.get("name").trim(),description:f.get("description").trim()||null});toast("Group created.","success");await loadGroups();renderPage();}catch(err){toast(err.message,"error");}});
    $("#join-group-form").addEventListener("submit",async e=>{e.preventDefault();const f=new FormData(e.target);try{await MoneyXAPI.groups.join({invite_code:f.get("code").trim()});toast("You joined the group.","success");await loadGroups();renderPage();}catch(err){toast(err.message,"error");}});
  }
  async function renderGroupDetails() {
    const id=new URLSearchParams(location.search).get("id")||activeGroup?.id;
    if(!id){location.href="groups.html";return;}
    try{const g=await MoneyXAPI.groups.get(id);shell(`${pageHeading("GROUP WORKSPACE",esc(g.name||"Group details"),esc(g.description||"Manage members and shared finances."),`<button class="button secondary" id="invite-btn">Invite member</button>`)}
      <div class="content-grid"><section class="panel"><div class="panel-heading"><h2>Members</h2><span class="pill">${(g.members||[]).length} members</span></div>${(g.members||[]).map(m=>`<div class="member-row"><div class="member-avatar">${esc(initials(m.full_name||m.name))}</div><div class="member-info"><strong>${esc(m.full_name||m.name)}</strong><small>${esc(m.role||"Member")}</small></div></div>`).join("")||empty("Member list unavailable","The group API did not return members.")}</section><section class="panel"><span class="eyebrow">INVITATIONS</span><h2>Bring your people in</h2><p>Create an invitation from this group and share its code privately.</p><div id="invite-result"></div></section></div>`);
      $("#invite-btn").addEventListener("click",async()=>{try{const r=await MoneyXAPI.groups.invite(id);$("#invite-result").innerHTML=`<div class="invite-code">${esc(r.invite_code)}</div>`;}catch(e){toast(e.message,"error");}});
    }catch(e){shell(`<div class="notice error">${esc(e.message)}</div>`);}
  }
  async function renderExpenses() {
    if(!activeGroup){shell(pageHeading("ACTIVITY","Expenses","Select or create a group to see expenses.")+empty("No active group","Choose a group from the top navigation."));return;}
    shell(`${pageHeading("GROUP LEDGER","Expenses","A transparent record of what the group spends.",`<a class="button primary" href="#add">＋ Add expense</a>`)}
    <section class="panel form-panel" id="expense-form-panel"><span class="eyebrow">NEW TRANSACTION</span><h2>Add an expense</h2><form id="expense-form" class="form-grid">
      <label>Amount (₹)<input name="amount" type="number" min="0.01" step="0.01" required placeholder="0.00"></label>
      <label>Category<select name="category" required><option value="">Choose category</option><option>Food</option><option>Travel</option><option>Shopping</option><option>Entertainment</option><option>Education</option><option>Utilities</option><option>Other</option></select></label>
      <label class="span-2">Description<input name="description" required maxlength="240" placeholder="What was the money spent on?"></label>
      <label>Payment source<select name="payment_source" required><option value="monthly_budget">Shared monthly budget</option><option value="personal_savings">My personal savings</option></select></label>
      <label>Date<input name="date" type="date" required></label>
      <div class="span-2 form-actions"><button class="button primary">Save expense</button><span class="muted">The server validates balances and ownership.</span></div>
    </form></section><section class="panel"><div class="panel-heading"><div><span class="eyebrow">TRANSACTION HISTORY</span><h2>All expenses</h2></div><input id="expense-search" class="search-input" placeholder="Search descriptions…" aria-label="Search expenses"></div><div id="expense-list"><div class="skeleton"></div></div></section>`);
    $("#expense-form").elements.date.value=new Date().toISOString().slice(0,10);
    $("#expense-form").addEventListener("submit",async e=>{e.preventDefault();const f=new FormData(e.target);const data={amount:Number(f.get("amount")),category:f.get("category"),description:f.get("description").trim(),payment_source:f.get("payment_source"),expense_date:f.get("date")};try{await MoneyXAPI.expenses.create(activeGroup.id,data);toast("Expense recorded.","success");e.target.reset();e.target.elements.date.value=new Date().toISOString().slice(0,10);await loadExpenseList();}catch(err){toast(err.message,"error");}});
    const expensePageSize=50;
    let expenseOffset=0, expenseItems=[], expenseSearch="", expenseRequestId=0, loadingMoreExpenses=false, expenseSearchTimer;
    async function loadExpenseList(append=false){
      if(append&&loadingMoreExpenses)return;
      const requestId=append?expenseRequestId:++expenseRequestId;
      if(append){loadingMoreExpenses=true;const button=$("#expense-load-more");if(button){button.disabled=true;button.textContent="Loading…";}}
      else{expenseOffset=0;expenseItems=[];loadingMoreExpenses=false;}
      try{
        const query=new URLSearchParams({limit:String(expensePageSize+1),offset:String(expenseOffset)});
        if(expenseSearch)query.set("search",expenseSearch);
        const response=await MoneyXAPI.expenses.list(activeGroup.id,`?${query}`);
        const page=Array.isArray(response)?response:(response.items||response.expenses||[]);
        if(requestId!==expenseRequestId)return;
        const visible=page.slice(0,expensePageSize);
        if(append)expenseItems.push(...visible);else expenseItems=visible;
        expenseOffset+=visible.length;
        $("#expense-list").innerHTML=tableExpenses(expenseItems)+(page.length>expensePageSize?'<button class="button secondary full" id="expense-load-more">Load more expenses</button>':"");
      }catch(error){
        if(requestId===expenseRequestId){
          if(append){const button=$("#expense-load-more");if(button){button.disabled=false;button.textContent="Load more expenses";}toast(error.message,"error");}
          else $("#expense-list").innerHTML=`<div class="notice error">${esc(error.message)}</div>`;
        }
      }finally{
        if(requestId===expenseRequestId)loadingMoreExpenses=false;
      }
    }
    $("#expense-list").addEventListener("click",event=>{if(event.target.closest("#expense-load-more"))loadExpenseList(true);});
    $("#expense-search").addEventListener("input",event=>{expenseSearch=event.target.value.trim();clearTimeout(expenseSearchTimer);expenseSearchTimer=setTimeout(()=>loadExpenseList(),250);});
    loadExpenseList();
    if(location.hash==="#add")setTimeout(()=>$("#expense-form-panel").scrollIntoView({behavior:"smooth"}),100);
  }
  async function renderSavings() {
    if(!activeGroup){shell(pageHeading("YOUR RESERVE","Savings","Select a group to view its savings.")+empty("No active group","Choose a group from the top navigation."));return;}
    shell(`${pageHeading("PERSONAL OWNERSHIP","Group savings","Everyone can see the group total and member balances.")}<div id="savings-data"><div class="skeleton"></div></div>`);
    try{const transactionPageSize=50;const transactionQuery=new URLSearchParams({limit:String(transactionPageSize+1),offset:"0"});const [g,m,t]=await Promise.all([MoneyXAPI.savings.group(activeGroup.id),MoneyXAPI.savings.mine(activeGroup.id),MoneyXAPI.savings.transactions(activeGroup.id,`?${transactionQuery}`)]);const members=Array.isArray(g)?g:(g.members||g.items||[]), total=g.total_group_savings??g.total_savings??0;let tx=Array.isArray(t)?t:(t.items||t.transactions||[]);let transactionOffset=Math.min(tx.length,transactionPageSize),hasMoreTransactions=tx.length>transactionPageSize,loadingTransactions=false;tx=tx.slice(0,transactionPageSize);
      $("#savings-data").innerHTML=`<div class="savings-hero"><div><span class="eyebrow">TOTAL GROUP SAVINGS</span><div class="savings-big">${money(total)}</div><p>Individually owned balances · ${esc(activeGroup.name)}</p></div><div class="savings-stamp">MX<br><small>RESERVE</small></div></div><div class="content-grid"><section class="panel"><div class="panel-heading"><h2>Member balances</h2></div>${members.map(x=>`<div class="member-row"><div class="member-avatar">${esc(initials(x.full_name||x.name))}</div><div class="member-info"><strong>${esc(x.full_name||x.name||"Member")}</strong><small>Personal savings</small></div><b>${money(x.balance??x.savings_balance??x.savings)}</b></div>`).join("")||empty("No member balances","Savings breakdown is not available.")}</section>
      <section class="panel"><span class="eyebrow">YOUR BALANCE</span><h2 class="own-balance">${money(m.balance??m.savings_balance??m.total??0)}</h2><p class="muted">Only you can withdraw from your savings.</p><form id="savings-action"><label>Amount (₹)<input name="amount" type="number" min="0.01" step="0.01" required></label><label>Note<input name="description" maxlength="255" placeholder="Optional note"></label><div class="button-row"><button class="button primary" name="action" value="deposit">Deposit</button><button class="button secondary" name="action" value="withdraw">Withdraw</button></div></form></section></div>
      <section class="panel"><div class="panel-heading"><h2>Savings activity</h2></div><div id="savings-history"></div></section>`;
      const renderSavingsHistory=()=>{$("#savings-history").innerHTML=`${tx.length?`<div class="transaction-list">${tx.map(x=>`<div class="transaction-row"><div><strong>${esc(x.description||x.type||"Savings transaction")}</strong><small>${esc((x.created_at||x.date||"").toString().slice(0,10))}</small></div><b>${money(x.amount)}</b></div>`).join("")}</div>`:empty("No savings transactions","Deposits, withdrawals and monthly rollovers will appear here.")}${hasMoreTransactions?'<button class="button secondary full" id="savings-load-more">Load more transactions</button>':""}`;};
      renderSavingsHistory();
      $("#savings-history").addEventListener("click",async event=>{
        const button=event.target.closest("#savings-load-more");
        if(!button||loadingTransactions)return;
        loadingTransactions=true;button.disabled=true;button.textContent="Loading…";
        try{
          const query=new URLSearchParams({limit:String(transactionPageSize+1),offset:String(transactionOffset)});
          const response=await MoneyXAPI.savings.transactions(activeGroup.id,`?${query}`);
          const page=Array.isArray(response)?response:(response.items||response.transactions||[]);
          const visible=page.slice(0,transactionPageSize);
          tx.push(...visible);transactionOffset+=visible.length;hasMoreTransactions=page.length>transactionPageSize;
          renderSavingsHistory();
        }catch(error){button.disabled=false;button.textContent="Load more transactions";toast(error.message,"error");}
        finally{loadingTransactions=false;}
      });
      $("#savings-action").addEventListener("submit",async e=>{e.preventDefault();const submitter=e.submitter;const f=new FormData(e.target);const data={amount:Number(f.get("amount")),description:f.get("description").trim()||(submitter.value==="deposit"?"Savings deposit":"Savings withdrawal")};try{if(submitter.value==="withdraw"&&!confirm("Withdraw this amount from your personal savings?"))return;await MoneyXAPI.savings[submitter.value](activeGroup.id,data);toast("Savings transaction completed.","success");renderSavings();}catch(err){toast(err.message,"error");}});
    }catch(e){$("#savings-data").innerHTML=`<div class="notice error">${esc(e.message)}</div>`;}
  }
  async function renderReports() {
    if(!activeGroup){shell(pageHeading("INSIGHTS","Reports","Select a group to view reports.")+empty("No active group","Choose a group from the top navigation."));return;}
    shell(`${pageHeading("YOUR MONTH IN VIEW","Reports","Understand the group's contributions, spending and rollover history.")}<div id="report-data"><div class="skeleton"></div></div>`);
    try{const d=await MoneyXAPI.reports(activeGroup.id);const rows=d.months||d.items||[{year:d.year,month:d.month,total_contributions:d.total_contributions,total_expenses:d.total_expenses,rollover:d.rollover}];const rollover=d.rollover?.distributed_amount??0;$("#report-data").innerHTML=`<div class="metric-grid"><article class="metric-card"><div class="metric-top">TOTAL CONTRIBUTIONS</div><div class="metric-value">${money(d.total_contributions)}</div></article><article class="metric-card"><div class="metric-top">TOTAL SPENDING</div><div class="metric-value">${money(d.total_expenses)}</div></article><article class="metric-card"><div class="metric-top">SAVINGS TRANSFERRED</div><div class="metric-value">${money(rollover)}</div></article><article class="metric-card"><div class="metric-top">MONTHS TRACKED</div><div class="metric-value">${rows.length}</div></article></div><section class="panel"><div class="panel-heading"><h2>Monthly history</h2></div>${rows.length?`<div class="table-wrap"><table><thead><tr><th>Month</th><th>Contributions</th><th>Expenses</th><th>Rollover</th></tr></thead><tbody>${rows.map(x=>`<tr><td>${esc(x.period||`${x.year}-${String(x.month).padStart(2,"0")}`)}</td><td>${money(x.total_contributions??x.contributions)}</td><td>${money(x.total_expenses??x.expenses)}</td><td>${money(x.rollover?.distributed_amount??x.rollover??x.savings_transferred)}</td></tr>`).join("")}</tbody></table></div>`:empty("No report history yet","Monthly reports will appear after the group has financial activity.")}</section>`;}catch(e){$("#report-data").innerHTML=`<div class="notice error">${esc(e.message)}</div>`;}
  }
  async function renderSettings() {
    shell(`${pageHeading("ACCOUNT","Settings","Manage your MoneyX experience and account security.")}<div class="settings-grid"><section class="panel"><span class="eyebrow">PROFILE</span><h2>Your account</h2><div class="profile-card"><div class="profile-large">${esc(initials(currentUser?.full_name||currentUser?.name))}</div><div><strong>${esc(currentUser?.full_name||currentUser?.name||"MoneyX user")}</strong><p>${esc(currentUser?.email||"")}</p></div></div><p class="muted">Profile editing depends on the profile endpoint enabled by your backend.</p></section><section class="panel"><span class="eyebrow">PREFERENCES</span><h2>Appearance</h2><div class="setting-row"><div><strong>Dark appearance</strong><small>Change the look of MoneyX on this device.</small></div><button class="switch" id="theme-switch" aria-label="Toggle dark mode"><span></span></button></div><div class="setting-row"><div><strong>Sign out</strong><small>End this authenticated session.</small></div><button class="button secondary" id="settings-logout">Sign out</button></div></section></div>`);
    const sw=$("#theme-switch");if(document.documentElement.dataset.theme==="dark")sw.classList.add("on");sw.addEventListener("click",()=>{setTheme(document.documentElement.dataset.theme==="dark"?"light":"dark");sw.classList.toggle("on");});
    $("#settings-logout").addEventListener("click",()=>$("#logout").click());
  }
  function authLayout(content) {
    app.innerHTML=`<main class="auth-layout"><section class="auth-brand"><a class="brand" href="login.html"><img src="assets/moneyx-logo.svg" alt=""><span>Money<span class="brand-x">X</span><small>Save Together. Spend Smarter.</small></span></a><div class="auth-art"><div class="art-ring ring-one"></div><div class="art-ring ring-two"></div><div class="art-copy"><span class="eyebrow">MONEY, WITH A PLAN</span><h1>Good habits.<br><em>Shared progress.</em></h1><p>A clearer view of what you save, what you spend, and what you build together.</p></div><div class="art-note"><span>MX / 01</span><strong>Make every rupee count.</strong></div></div><div class="auth-foot">PRIVATE GROUPS · CLEAR RECORDS · BETTER HABITS</div></section><section class="auth-main"><button class="auth-theme" id="theme-toggle" aria-label="Toggle theme">◐</button><div class="auth-card">${content}</div></section></main><div id="toast" class="toast" role="status" aria-live="polite"></div>`;
    $("#theme-toggle").addEventListener("click",()=>setTheme(document.documentElement.dataset.theme==="dark"?"light":"dark"));
  }
  function renderLogin(){authLayout(`<span class="eyebrow">WELCOME BACK</span><h2>Sign in to MoneyX</h2><p class="auth-sub">Your shared money space is waiting.</p><form id="login-form"><label>Email address<input name="email" type="email" autocomplete="username" required placeholder="you@example.com"></label><label>Password<input name="password" type="password" autocomplete="current-password" required placeholder="Enter your password"></label><div class="form-between"><label class="check-label"><input type="checkbox" name="remember"> Remember me</label><a href="forgot-password.html">Forgot password?</a></div><button class="button primary full">Sign in</button></form><p class="auth-switch">New to MoneyX? <a href="register.html">Create an account</a></p><p class="auth-switch"><a href="verify-email.html">Need a verification email? Resend it.</a></p><p class="auth-legal">By continuing, you agree to use MoneyX responsibly.</p>`);
    $("#login-form").addEventListener("submit",async e=>{e.preventDefault();const b=e.target.querySelector("button");b.disabled=true;b.textContent="Signing in…";const f=new FormData(e.target);try{await MoneyXAPI.auth.login({email:f.get("email"),password:f.get("password")});location.href="index.html";}catch(err){toast(err.message,"error");b.disabled=false;b.textContent="Sign in";}});
  }
  function renderRegister(){authLayout(`<span class="eyebrow">GET STARTED</span><h2>Create your account</h2><p class="auth-sub">Start saving smarter, together.</p><form id="register-form"><label>Full name<input name="full_name" required maxlength="100" autocomplete="name" placeholder="Your name"></label><label>Email address<input name="email" type="email" required maxlength="255" autocomplete="email" placeholder="you@example.com"></label><label>Password<input name="password" type="password" minlength="8" maxlength="128" pattern="(?=.*[A-Z])(?=.*[a-z])(?=.*[0-9])(?=.*[^A-Za-z0-9]).{8,128}" title="Use 8–128 characters with uppercase, lowercase, a number, and a special character." required autocomplete="new-password" placeholder="Create a strong password"><small class="muted">Use 8–128 characters with uppercase, lowercase, a number, and a special character.</small></label><label>Confirm password<input name="confirm" type="password" minlength="8" maxlength="128" required autocomplete="new-password" placeholder="Enter password again"></label><label class="check-label"><input type="checkbox" required> I agree to the terms and privacy policy.</label><button class="button primary full">Create account</button></form><p class="auth-switch">Already have an account? <a href="login.html">Sign in</a></p>`);
    $("#register-form").addEventListener("submit",async e=>{e.preventDefault();const form=e.target;const button=form.querySelector("button");const f=new FormData(form);if(f.get("password")!==f.get("confirm")){toast("Passwords do not match.","error");return;}button.disabled=true;button.textContent="Creating account…";try{const user=await MoneyXAPI.auth.register({full_name:f.get("full_name").trim(),email:f.get("email").trim(),password:f.get("password"),confirm_password:f.get("confirm")});toast(user.email_verified?"Account created. You can now sign in.":"Account created. Check your email to verify it.","success");setTimeout(()=>location.href="login.html",1600);}catch(err){toast(err.message,"error");button.disabled=false;button.textContent="Create account";}});
  }
  function renderForgot(){authLayout(`<span class="eyebrow">ACCOUNT RECOVERY</span><h2>Reset your password</h2><p class="auth-sub">Enter your email and we'll send recovery instructions if the account is eligible.</p><form id="forgot-form"><label>Email address<input name="email" type="email" required autocomplete="email" placeholder="you@example.com"></label><button class="button primary full">Send reset link</button></form><p class="auth-switch"><a href="login.html">← Back to sign in</a></p>`);$("#forgot-form").addEventListener("submit",async e=>{e.preventDefault();try{await MoneyXAPI.auth.forgot({email:new FormData(e.target).get("email")});toast("If the account exists, recovery instructions have been sent.","success");}catch(err){toast(err.message,"error");}});}
  function renderReset(){authLayout(`<span class="eyebrow">SECURE YOUR ACCOUNT</span><h2>Choose a new password</h2><p class="auth-sub">Use a strong password you haven't used elsewhere.</p><form id="reset-form"><label>New password<input name="password" type="password" minlength="8" required autocomplete="new-password"></label><label>Confirm password<input name="confirm" type="password" minlength="8" required autocomplete="new-password"></label><button class="button primary full">Update password</button></form><p class="auth-switch"><a href="login.html">Back to sign in</a></p>`);$("#reset-form").addEventListener("submit",async e=>{e.preventDefault();const f=new FormData(e.target);if(f.get("password")!==f.get("confirm"))return toast("Passwords do not match.","error");const token=new URLSearchParams(location.search).get("token");if(!token)return toast("Password reset token is missing from the link.","error");try{await MoneyXAPI.auth.reset({token,new_password:f.get("password"),confirm_password:f.get("confirm")});toast("Password updated. Sign in with your new password.","success");setTimeout(()=>location.href="login.html",1400);}catch(err){toast(err.message,"error");}});}
  function renderVerify(){
    const token=new URLSearchParams(location.search).get("token")||"";
    authLayout(`<span class="eyebrow">EMAIL VERIFICATION</span><h2>Verify your email</h2><p class="auth-sub">${token?"We’re confirming your MoneyX email address.":"Enter the verification token from your email."}</p><form id="verify-form"><label>Verification token<input name="token" required value="${esc(token)}" placeholder="Paste verification token"></label><button class="button primary full">Verify email</button></form><div class="section-title"><h3>Need another verification link?</h3></div><form id="resend-verification-form"><label>Email address<input name="email" type="email" required autocomplete="email" placeholder="you@example.com"></label><button class="button secondary full">Resend verification email</button></form><p class="auth-switch"><a href="login.html">Back to sign in</a></p>`);
    const verifyForm=$("#verify-form");
    const verifyButton=verifyForm.querySelector("button");
    const verify=async value=>{verifyButton.disabled=true;verifyButton.textContent="Verifying…";try{await MoneyXAPI.auth.verify({token:value});verifyButton.textContent="Email verified";toast("Email verified. You can sign in.","success");}catch(err){verifyButton.disabled=false;verifyButton.textContent="Verify email";toast(err.message,"error");}};
    verifyForm.addEventListener("submit",async e=>{e.preventDefault();await verify(new FormData(e.target).get("token"));});
    if(token)verify(token);
    $("#resend-verification-form").addEventListener("submit",async e=>{e.preventDefault();const form=e.target;const button=form.querySelector("button");button.disabled=true;button.textContent="Sending…";try{const f=new FormData(form);await MoneyXAPI.auth.resendVerification({email:f.get("email")});toast("If an unverified account exists, a new link has been sent.","success");}catch(err){toast(err.message,"error");}finally{button.disabled=false;button.textContent="Resend verification email";}});
  }
  async function renderPage(){if(["login","register","forgot","reset","verify"].includes(page)){({login:renderLogin,register:renderRegister,forgot:renderForgot,reset:renderReset,verify:renderVerify})[page]();return;}
    try{await ensureAuth();await loadGroups();const fn={dashboard:renderDashboard,groups:renderGroups,"group-details":renderGroupDetails,expenses:renderExpenses,savings:renderSavings,reports:renderReports,settings:renderSettings}[page]||renderDashboard;await fn();}catch(e){if(!location.pathname.endsWith("login.html")){app.innerHTML=`<main class="fatal"><img src="assets/moneyx-logo.svg"><h1>MoneyX could not load</h1><p>${esc(e.message)}</p><a class="button primary" href="login.html">Go to sign in</a></main>`;}}
  }
  if ("serviceWorker" in navigator && window.isSecureContext) {
    navigator.serviceWorker.register("./service-worker.js").catch(error => {
      console.error("MoneyX service worker registration failed:", error);
    });
  }
  renderPage();
})();