'use strict';

/* ============ 基础工具 ============ */
var API = {
  get: function(path){ return fetch(path).then(function(r){return r.json();}); },
  post: function(path, body){ return fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})}).then(function(r){return r.json();}); },
  del: function(path){ return fetch(path,{method:'DELETE'}).then(function(r){return r.json();}); }
};
function money(n){ n=Number(n)||0; return '¥'+n.toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}); }
function esc(s){ return String(s==null?'':s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];}); }
function toast(msg,isError){
  var t=document.getElementById('toast');
  t.textContent=msg;
  t.classList.toggle('error',!!isError);   // 错误用红底、停留更久，便于看清原因
  t.classList.add('show');
  clearTimeout(t._t);
  t._t=setTimeout(function(){t.classList.remove('show');},isError?6000:2200);
}
function todayStr(){ var d=new Date(); return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0'); }

var STATUS = {pending:'待报销',submitted:'已提交',awaiting_invoice:'待回票',done:'报销结束'};
var CATS = [];
var WORDS = [];
var REMINDERS = [];
var RECEIVABLES = [];
var RECEIPTS = [];        // v1.36：收款处理记录（实际收款日期+备注）
var allRecords = [];
var BATCHES = [];          // v1.13：批量变更清单（名称 = 当时勾选的汇总金额）
var SAVED_LISTS = [];      // v1.14：已保存的筛选条件列表（页签）
var RECORDPAYDUE = [];     // v1.35：记录级付款提醒（后端 get_meta 统一口径）
var CAL_REMINDERS = [];    // v1.37：自定义日历提醒
var CAL_AGENDA = {};       // v1.37：日历全部提醒来源按日期汇总

/* ============ 分段日期输入：年(4位) → 月(2位) → 日(2位) ============
   把原生 input[type=date] 增强为「年 / 月 / 日」三段文本框：
   - 年份最多 4 位，输满 4 位自动跳到月份；月份输满 2 位自动跳到日期。
   - 三段是「权威数据源」：读取日期用 DateSeg.read()，回显用 DateSeg.set()。
     不再依赖隐藏的原生 input 的 .value 是否被浏览器正确同步，
     避免输入法 / 粘贴 / 自动填充 / 弹窗回显时序导致合同日期等丢失。
   - 隐藏的原生 input 仍持续写回（兼容既有 .value 读取与导出），
     三段未填完整时其 .value 为空串，避免半成品日期被提交。 */
var DateSeg = {
  enhance: function(orig){
    if(!orig || orig._dsEnhanced) return;
    orig._dsEnhanced=true;
    var wrap=document.createElement('span'); wrap.className='date-seg';
    if(orig.parentNode) orig.parentNode.insertBefore(wrap,orig);
    wrap.appendChild(orig);
    orig.classList.add('ds-orig');
    orig.style.display='none';       // 双保险：即使样式表未加载也不露出原生日期控件
    var y=DateSeg.part('ds-y',4,'年'), m=DateSeg.part('ds-m',2,'月'), d=DateSeg.part('ds-d',2,'日');
    wrap.appendChild(y); wrap.appendChild(DateSeg.sep());
    wrap.appendChild(m); wrap.appendChild(DateSeg.sep()); wrap.appendChild(d);
    orig._dsParts={y:y,m:m,d:d};
    DateSeg.bind(orig,wrap,y,m,d);
    DateSeg.pull(orig);
  },
  part: function(cls,max,label){
    var i=document.createElement('input');
    i.type='text'; i.className='ds-part '+cls; i.maxLength=max;
    i.setAttribute('inputmode','numeric'); i.setAttribute('autocomplete','off');
    i.setAttribute('aria-label',label);
    i.placeholder = max===4?'YYYY':(label==='月'?'MM':'DD');
    return i;
  },
  sep: function(){ var s=document.createElement('span'); s.className='ds-sep'; s.textContent='-'; return s; },
  digits: function(el){
    var max=Number(el.maxLength)||2;
    var v=String(el.value||'').replace(/\D/g,'').slice(0,max);
    if(el.value!==v) el.value=v;
    return v;
  },
  bind: function(orig,wrap,y,m,d){
    var parts=[y,m,d];
    function write(){
      var r=DateSeg.validate(orig,'');
      orig.value=r.ok?r.value:'';
      DateSeg.markInput(orig);        // 三段填满且非法时立即标红，边填边提示
    }
    parts.forEach(function(el,idx){
      el.addEventListener('input',function(){
        var v=DateSeg.digits(el);
        if(idx===0 && v.length===4) m.focus();
        else if(idx===1 && v.length===2) d.focus();
        write();
      });
      // 输入法结束、浏览器自动填充、失焦等路径同样写回，
      // 保证隐藏的原生 input 一定与三段显示一致（合同日期不再丢）。
      ['change','blur','compositionend'].forEach(function(ev){ el.addEventListener(ev,write); });
      el.addEventListener('keydown',function(e){
        if(e.key==='Backspace' && el.value==='' && idx>0){ parts[idx-1].focus(); }
        else if(e.key==='ArrowLeft' && el.selectionStart===0 && idx>0){ parts[idx-1].focus(); e.preventDefault(); }
        else if(e.key==='ArrowRight' && el.selectionStart===String(el.value).length && idx<2){ parts[idx+1].focus(); e.preventDefault(); }
      });
    });
    wrap.addEventListener('paste',function(e){
      var cd=e.clipboardData||window.clipboardData; if(!cd) return;
      var s=String(cd.getData('text')||'').trim();
      var mt=s.match(/^(\d{4})[-\/.](\d{1,2})[-\/.](\d{1,2})$/);
      if(!mt) return;
      e.preventDefault();
      y.value=mt[1]; m.value=String(Number(mt[2])).padStart(2,'0'); d.value=String(Number(mt[3])).padStart(2,'0');
      write(); d.focus();
    });
  },
  /* 由三段直接拼出 YYYY-MM-DD；未填完整或非法日期返回空串。
     这是唯一的日期取值入口，不读隐藏 input 的 .value。 */
  _compose: function(yy,mm,dd){
    if(yy.length!==4 || !mm || !dd) return '';
    var mi=Number(mm), di=Number(dd);
    if(!(mi>=1&&mi<=12&&di>=1&&di<=31)) return '';
    var chk=new Date(Number(yy),mi-1,di);
    if(chk.getFullYear()!==Number(yy)||chk.getMonth()!==mi-1||chk.getDate()!==di) return '';
    return yy+'-'+String(mi).padStart(2,'0')+'-'+String(di).padStart(2,'0');
  },
  read: function(orig){
    if(!orig) return '';
    if(!orig._dsParts) return String(orig.value||'');
    var p=orig._dsParts;
    return DateSeg._compose(DateSeg.digits(p.y),DateSeg.digits(p.m),DateSeg.digits(p.d));
  },
  /* 回显：直接把值写入三段（不经原生 input 读回），
     避免浏览器对 display:none 的 date input 做值净化导致显示为空。 */
  set: function(orig,val){
    if(!orig) return;
    var s=String(val==null?'':val).trim();
    var mt=s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/);
    if(orig._dsParts){
      var p=orig._dsParts;
      p.y.value=mt?mt[1]:'';
      p.m.value=mt?String(Number(mt[2])).padStart(2,'0'):'';
      p.d.value=mt?String(Number(mt[3])).padStart(2,'0'):'';
    }
    orig.value=mt?DateSeg._compose(mt[1],String(Number(mt[2])),String(Number(mt[3]))):s;
  },
  flush: function(orig){
    if(!orig || !orig._dsParts) return;
    orig.value=DateSeg.read(orig);
  },
  flushAll: function(){
    document.querySelectorAll('input.ds-orig').forEach(function(o){ DateSeg.flush(o); });
  },
  /* 逐项校验日期，给出「人能看懂」的错误原因。
     返回 {ok, value, error, part}；part 指出该聚焦哪一段（0年/1月/2日）。
     required=true 时全空也报错（用于必填日期）。 */
  validate: function(orig,label,required){
    var L=label||'日期';
    if(!orig) return {ok:true,value:'',error:''};
    var p=orig._dsParts;
    if(!p) return {ok:true,value:String(orig.value||'').trim(),error:''};
    var yy=DateSeg.digits(p.y), mm=DateSeg.digits(p.m), dd=DateSeg.digits(p.d);
    if(!yy && !mm && !dd){
      if(required) return {ok:false,value:'',part:0,error:L+'不能为空，请填写完整'};
      return {ok:true,value:'',error:''};
    }
    if(yy.length!==4) return {ok:false,value:'',part:0,error:L+'：年份请填 4 位数字（如 2026），当前只有 '+yy.length+' 位'};
    if(!mm) return {ok:false,value:'',part:1,error:L+'：请填写月份'};
    if(!dd) return {ok:false,value:'',part:2,error:L+'：请填写日'};
    var y=Number(yy), mi=Number(mm), di=Number(dd);
    if(mi<1||mi>12) return {ok:false,value:'',part:1,error:L+'：月份只能是 1-12，填了 '+mi};
    var days=new Date(y,mi,0).getDate();     // 该月真实天数（自动处理闰年 2 月）
    if(di<1||di>days) return {ok:false,value:'',part:2,error:L+'：'+y+'年'+mi+'月只有 '+days+' 天，没有 '+di+' 日'};
    var val=DateSeg._compose(yy,mm,dd);
    if(!val) return {ok:false,value:'',part:2,error:L+'：不是有效日期'};
    return {ok:true,value:val,error:''};
  },
  /* 批量校验：有错立即返回（不保存），并把出错字段标红、聚焦到对应段。
     全部通过时把规范化后的 YYYY-MM-DD 写回隐藏 input。 */
  check: function(fields){
    for(var i=0;i<fields.length;i++){
      var f=fields[i], r=DateSeg.validate(f.el,f.label,f.required);
      DateSeg.mark(f.el,!r.ok);
      if(!r.ok){
        if(f.el && f.el._dsParts){
          var seg=[f.el._dsParts.y,f.el._dsParts.m,f.el._dsParts.d][r.part||0];
          if(seg && seg.focus) seg.focus();
        }
        return r;
      }
      if(f.el) f.el.value=r.value;
    }
    return {ok:true,value:'',error:''};
  },
  mark: function(orig,bad){
    if(!orig || !orig.parentNode) return;
    if(bad) orig.parentNode.classList.add('ds-invalid');
    else orig.parentNode.classList.remove('ds-invalid');
  },
  markInput: function(orig){
    if(!orig || !orig._dsParts) return;
    var p=orig._dsParts;
    var filled=!!(p.y.value && p.m.value && p.d.value);
    DateSeg.mark(orig, filled && !DateSeg.validate(orig,'').ok);
  },
  pull: function(orig){
    if(!orig._dsParts) return;
    var p=orig._dsParts, v=String(orig.value||'');
    var mt=v.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/);
    p.y.value=mt?mt[1]:'';
    p.m.value=mt?String(Number(mt[2])).padStart(2,'0'):'';
    p.d.value=mt?String(Number(mt[3])).padStart(2,'0'):'';
  },
  syncAll: function(){
    document.querySelectorAll('input.ds-orig').forEach(function(o){ DateSeg.pull(o); });
  },
  enhanceAll: function(root){
    (root||document).querySelectorAll('input[type=date]').forEach(function(o){
      if(o.hasAttribute('data-no-ds')) return;   // 日志筛选等需用原生值的日期框不增强
      DateSeg.enhance(o);
    });
  }
};

/* ============ 导航 ============ */
var App = {
  page: 'dashboard',
  go: function(page){
    App.page=page;
    // v1.20：记住当前模块，重新打开软件时默认回到上次所在页面
    try{ localStorage.setItem('xz_last_page',page); }catch(e){}
    document.querySelectorAll('.nav-item').forEach(function(n){ n.classList.toggle('active', n.dataset.page===page); });
    document.querySelectorAll('.page').forEach(function(p){ p.classList.toggle('active', p.id==='page-'+page); });
    var titles={dashboard:'看板',calendar:'日历提醒',records:'费用记录',cycle:'周期付款',receivable:'收款',assets:'资产管理',report:'报表',trash:'回收站',oplog:'操作日志',settings:'设置'};
    document.getElementById('pageTitle').textContent=titles[page];
    if(page==='calendar') Cal.render();
    if(page==='records'){ Record.load(); Record.loadBatches(); Record.loadLists(); }
    if(page==='dashboard') Dashboard.refresh();
    if(page==='cycle') Cycle.render();
    if(page==='receivable') Receive.render();
    if(page==='assets') Asset.load();
    if(page==='report') Report.refresh();
    if(page==='trash') Trash.load();
    if(page==='oplog') OpLog.load();
    if(page==='settings'){ Settings.refresh(); Asset.loadRule(); }
  },
  init: function(){
    document.querySelectorAll('.nav-item').forEach(function(n){ n.onclick=function(){App.go(n.dataset.page);}; });
    document.getElementById('todayText').textContent=new Date().toLocaleDateString('zh-CN',{year:'numeric',month:'long',day:'numeric',weekday:'long'});
    App.loadVersion();
    API.get('/api/meta').then(function(meta){
      App.applyMeta(meta);
      App.fillCats(); App.fillStatusSelects();
      Asset.loadRule();
      // v1.20：恢复上次所在模块；无效值回退到看板
      var pages=['dashboard','calendar','records','cycle','receivable','assets','report','trash','oplog','settings'];
      var last='dashboard';
      try{ last=localStorage.getItem('xz_last_page')||'dashboard'; }catch(e){}
      if(pages.indexOf(last)<0) last='dashboard';
      App.go(last);
    }).catch(function(e){ toast('加载失败：'+e.message); });
    API.get('/api/stats').then(function(s){ document.getElementById('dbSize').textContent='数据库 '+(s.db_size/1024).toFixed(1)+' KB'; });
    if(typeof Cal!=='undefined' && Cal.checkPopups) Cal.checkPopups();   // v1.37：补弹到点未展示的日历提醒
  },
  // 版本号由后端统一提供，界面不再硬编码，升级后自动对齐当前版本
  loadVersion: function(){
    return API.get('/api/version').then(function(v){
      var ver = (v && v.version) ? v.version : '';
      ['footVersion','aboutVer'].forEach(function(id){
        var el = document.getElementById(id);
        if(el) el.textContent = ver;
      });
    }).catch(function(){});
  },
  applyMeta: function(meta){
    CATS=meta.categories||[]; WORDS=meta.summaryWords||[];
    REMINDERS=meta.reminders||[]; RECEIVABLES=meta.receivables||[];
    RECEIPTS=meta.receivableReceipts||[];
    RECORDPAYDUE=meta.recordPayDue||[];
    CAL_REMINDERS=meta.calendarReminders||[];
    CAL_AGENDA=meta.calendarAgenda||{};
    if(typeof Receipt!=='undefined' && Receipt.render) Receipt.render();
    if(typeof Cal!=='undefined' && Cal.render) Cal.render();
    if(typeof Cal!=='undefined' && Cal.badge) Cal.badge();
    if(meta.status) STATUS=meta.status;
    App.updateTrashBadge(meta.trashCount||0);
    App.updateDashboardBadge(Dashboard.reminderCount());
  },
  updateTrashBadge: function(n){
    var b=document.getElementById('trashBadge'); if(!b) return;
    b.textContent=n>0?String(n):'';
    b.classList.toggle('show',n>0);
  },
  // v1.20：看板角标只统计付款+收款待办条数
  updateDashboardBadge: function(n){
    var b=document.getElementById('dashBadge'); if(!b) return;
    b.textContent=n>0?String(n):'';
    b.classList.toggle('show',n>0);
  },
  fillCats: function(){
    var opts=CATS.map(function(c){return '<option value="'+c.id+'">'+esc(c.name)+'</option>';}).join('');
    ['recFilterCat','rpCat','fCat','rmCat','wCat'].forEach(function(id){ var el=document.getElementById(id); if(el) el.innerHTML='<option value="">全部类别</option>'+opts; });
    document.getElementById('fCat').innerHTML=opts;
    document.getElementById('rmCat').innerHTML=opts;
    document.getElementById('wCat').innerHTML=opts;
    document.getElementById('recFilterCat').innerHTML='<option value="">全部类别</option>'+opts;
  },
  fillStatusSelects: function(){
    var opts=Object.keys(STATUS).map(function(k){return '<option value="'+k+'">'+STATUS[k]+'</option>';}).join('');
    document.getElementById('recFilterStatus').innerHTML='<option value="">全部状态</option>'+opts;
    document.getElementById('rpStatus').innerHTML='<option value="">全部状态</option>'+opts;
    document.getElementById('batchTarget').innerHTML=opts;
    document.getElementById('fStatus').innerHTML=opts;
  },
  reloadMeta: function(){
    return API.get('/api/meta').then(function(meta){ App.applyMeta(meta); });
  },
  yearList: function(from,to){
    var y=new Date().getFullYear(), arr=[];
    for(var i=y-from;i<=y+to;i++) arr.push(i);
    return arr;
  }
};

/* ============ v1.20 列表列显示设置 ============ */
// idx 为表格中的列序号（含最左侧勾选框，从 1 起）；勾选框列与操作列始终显示。
var COLUMN_DEFS = {
  records: [
    {key:'status',label:'状态',idx:2},
    {key:'date',label:'费用发生日期',idx:3},
    {key:'summary',label:'费用摘要',idx:4},
    {key:'category',label:'类别',idx:5},
    {key:'payee',label:'收款公司',idx:6},
    {key:'amount',label:'金额',idx:7},
    {key:'note',label:'备注',idx:8},
    {key:'pay_due_date',label:'付款提醒',idx:9}
  ],
  assets: [
    {key:'status',label:'状态',idx:1},
    {key:'card_no',label:'卡片编号',idx:2},
    {key:'asset_no',label:'资产编号',idx:3},
    {key:'name',label:'固定资产名称',idx:4},
    {key:'spec',label:'规格型号',idx:5},
    {key:'unit',label:'单位',idx:6},
    {key:'price',label:'单价',idx:7},
    {key:'purchase_date',label:'购置日期',idx:8},
    {key:'location',label:'所在地点',idx:9},
    {key:'device_no',label:'设备编号',idx:10},
    {key:'owner',label:'责任人',idx:11},
    {key:'scrap_date',label:'报废日期',idx:12},
    {key:'note',label:'备注',idx:13}
  ]
};
var Columns = {
  storeKey: 'xz_column_visibility_v1',
  current: 'records',
  read: function(){
    try{ return JSON.parse(localStorage.getItem(this.storeKey)||'{}')||{}; }catch(e){ return {}; }
  },
  write: function(st){
    try{ localStorage.setItem(this.storeKey,JSON.stringify(st)); }catch(e){}
  },
  isVisible: function(list,key){
    var st=this.read()[list]||{};
    return st[key]!==false;
  },
  apply: function(list){
    var defs=COLUMN_DEFS[list]||[];
    var table=(list==='records')?document.querySelector('#page-records table'):document.querySelector('.asset-table');
    if(!table) return;
    var st=this.read()[list]||{};
    var trs=table.querySelectorAll('tr');
    defs.forEach(function(c){
      var show=st[c.key]!==false;
      Array.prototype.forEach.call(trs,function(tr){
        var cell=tr.children[c.idx-1];
        if(cell) cell.style.display=show?'':'none';
      });
    });
  },
  open: function(list){
    this.current=list;
    var title=document.getElementById('columnModalTitle');
    if(title) title.textContent=(list==='records'?'费用记录':'资产管理')+' · 列设置';
    var st=this.read()[list]||{};
    var html=(COLUMN_DEFS[list]||[]).map(function(c){
      return '<label><input type="checkbox" class="colchk" data-key="'+c.key+'" '+(st[c.key]===false?'':'checked')+'> '+c.label+'</label>';
    }).join('');
    var box=document.getElementById('columnCheckList');
    if(box) box.innerHTML=html;
    var modal=document.getElementById('columnModal');
    if(modal){ modal.classList.add('show'); modal.scrollTop=0; }
  },
  close: function(){
    var m=document.getElementById('columnModal'); if(m) m.classList.remove('show');
  },
  toggleAll: function(on){
    document.querySelectorAll('#columnCheckList .colchk').forEach(function(c){ c.checked=!!on; });
  },
  resetDefault: function(){ this.toggleAll(true); },
  save: function(){
    var st=this.read(), cur={}, any=false;
    document.querySelectorAll('#columnCheckList .colchk').forEach(function(c){
      cur[c.dataset.key]=c.checked; if(c.checked) any=true;
    });
    if(!any){ toast('至少保留一个显示字段',true); return; }
    st[this.current]=cur;
    this.write(st);
    this.apply(this.current);
    this.close();
    toast('列显示设置已保存');
  }
};

/* ============ 看板 ============ */
var Dashboard = {
  refresh: function(){
    API.get('/api/records').then(function(res){
      allRecords=res.records||[];
      var now=new Date(), ym=now.getFullYear()+'-'+String(now.getMonth()+1).padStart(2,'0');
      var monthAmt=allRecords.filter(function(r){return r.date.indexOf(ym)===0;}).reduce(function(a,r){return a+r.amount;},0);
      document.getElementById('kpiMonth').textContent=money(monthAmt);
      ['pending','awaiting_invoice','done','submitted'].forEach(function(st){
        var list=allRecords.filter(function(r){return r.status===st;});
        var amt=list.reduce(function(a,r){return a+r.amount;},0);
        var el={pending:'kpiPending',awaiting_invoice:'kpiInvoice',done:'kpiDone'}[st];
        if(el){ document.getElementById(el).textContent=list.length; document.getElementById(el+'Amt').textContent=money(amt); }
      });
      Dashboard.renderTodos();
    });
  },
  /* v1.33：待办按每个状态单独折叠，各自默认折叠、单击展开；本次会话内记住展开状态 */
  foldState: {},
  toggleFold: function(key){
    Dashboard.foldState[key]=!Dashboard.foldState[key];
    var el=document.querySelector('.todo-fold[data-fold="'+key+'"]');
    if(el) el.classList.toggle('collapsed',!Dashboard.foldState[key]);
  },
  fold: function(key,title,tag,body){
    var open=!!Dashboard.foldState[key];
    return '<div class="todo-fold'+(open?'':' collapsed')+'" data-fold="'+key+'">'+
      '<div class="todo-fold-h" onclick="Dashboard.toggleFold(\''+key+'\')" title="单击展开/收起">'+
      '<b>'+title+'</b><span class="tag">'+tag+'</span><span class="todo-fold-arrow">▾</span></div>'+
      '<div class="todo-fold-b">'+body+'</div></div>';
  },
  renderTodos: function(){
    var groups=[
      {key:'pending',label:'待报销'},
      {key:'submitted',label:'已提交（待跟进）'},
      {key:'awaiting_invoice',label:'待回票'}
    ];
    var html='';
    // 重要提醒（周期付款、收款）不折叠，始终排在最前列
    var important = Dashboard.dueGroups(REMINDERS, '周期付款', 'pay')
                   + Dashboard.dueGroups(RECEIVABLES, '收款', 'receive');
    if(important) html += '<div class="todo-important-h">重要提醒</div>' + important;
    // 每个费用状态一个独立折叠块
    groups.forEach(function(g){
      var list=allRecords.filter(function(r){return r.status===g.key;});
      if(!list.length) return;
      var amt=list.reduce(function(a,r){return a+r.amount;},0);
      var body='';
      list.slice(0,8).forEach(function(r){
        body+='<div class="todo-item"><div><div class="t1">'+esc(r.summary)+' <span class="muted">· '+esc(r.category_name||'')+'</span></div>'+
          '<div class="t2">'+r.date+' · '+money(r.amount)+'</div></div>'+
          '<button class="btn sm" onclick="Record.openForm('+r.id+',null,true)">处理</button></div>';
      });
      if(list.length>8) body+='<div class="small muted">另有 '+(list.length-8)+' 笔…</div>';
      html += Dashboard.fold(g.key, g.label, list.length+' 笔 · '+money(amt), body);
    });
    // v1.35：记录级付款提醒独立折叠块（默认折叠，只列进入提前窗口且未处理的）
    var pays=(RECORDPAYDUE||[]).filter(function(it){return it.in_window && !it.handled;});
    if(pays.length){
      var pbody='';
      pays.forEach(function(it){
        var txt=it.left===0?'今天应付':('还有 '+it.left+' 天应付');
        pbody+='<div class="todo-item"><div><div class="t1">'+esc(it.summary)+
          ' <span class="badge amber">'+txt+'</span></div>'+
          '<div class="t2">应付 '+it.pay_due_date+' · '+money(it.amount)+
          ' · 提前 '+it.pay_due_ahead+' 天提醒</div></div>'+
          '<button class="btn sm" onclick="Dashboard.handlePayDue(this,'+it.id+',\''+it.key+'\')">处理</button></div>';
      });
      html += Dashboard.fold('paydue','付款提醒',pays.length+' 笔',pbody);
    }
    // 合同到期提醒也是一个独立折叠块
    var contracts = REMINDERS.map(function(r){return {r:r,kind:'周期付款',page:'cycle'};})
      .concat(RECEIVABLES.map(function(r){return {r:r,kind:'收款',page:'receivable'};}))
      .filter(function(x){return x.r.enabled && x.r.contract_end && x.r.contract_warn;});
    if(contracts.length){
      var cbody='';
      contracts.forEach(function(x){
        var r=x.r, left=r.contract_days_left;
        var txt=left<0?('已到期 '+Math.abs(left)+' 天'):(left===0?'今天到期':('还有 '+left+' 天到期'));
        var period=(r.contract_start||'—')+' ~ '+(r.contract_end||'—');
        cbody+='<div class="todo-item"><div><div class="t1">'+esc(r.name)+
          ' <span class="badge '+(left<0?'warn':'amber')+'">'+txt+'</span></div>'+
          '<div class="t2">'+x.kind+' · 合同有效期 '+period+
          (r.payer?' · 付款方：'+esc(r.payer):'')+'</div></div>'+
          '<button class="btn sm" onclick="App.go(\''+x.page+'\')">查看</button></div>';
      });
      html += Dashboard.fold('contract','合同到期提醒',contracts.length+' 份',cbody);
    }
    // v1.37：日历提醒独立折叠块（未处理的自定义提醒）
    var cals=(CAL_REMINDERS||[]).filter(function(it){return !it.done_at;});
    if(cals.length){
      var calBody='';
      cals.slice(0,8).forEach(function(it){
        calBody+='<div class="todo-item"><div><div class="t1">'+esc(it.title)+'</div>'+
          '<div class="t2">'+esc(it.remind_date)+' '+(it.remind_time||'按天提醒')+
          (it.note?' · 备注：'+esc(it.note):'')+'</div></div>'+
          '<button class="btn sm" onclick="Dashboard.handleCalRem(this,'+it.id+')">处理</button></div>';
      });
      if(cals.length>8) calBody+='<div class="small muted">另有 '+(cals.length-8)+' 条…</div>';
      html += Dashboard.fold('calrem','日历提醒',cals.length+' 条',calBody);
    }
    App.updateDashboardBadge(Dashboard.reminderCount());
    document.getElementById('todoList').innerHTML=html;
  },
  // v1.20：看板角标口径 = 进入提醒窗口的付款/收款期次 + 付款/收款合同到期提醒
  reminderCount: function(){
    var n=0;
    [REMINDERS,RECEIVABLES].forEach(function(rules){
      (rules||[]).forEach(function(r){
        if(!r.enabled || r.handled) return;
        (r.due_items||[]).forEach(function(it){
          if(!it.notified && !it.expired && it.in_window) n++;
        });
        if(r.contract_end && r.contract_warn) n++;
      });
    });
    (RECORDPAYDUE||[]).forEach(function(it){ if(it.in_window && !it.handled) n++; });
    (CAL_REMINDERS||[]).forEach(function(it){ if(!it.done_at) n++; });
    return n;
  },
  // v1.37：看板处理自定义日历提醒
  handleCalRem: function(btn,id){
    if(btn) btn.disabled=true;
    API.post('/api/calendar/reminder/handle',{id:id}).then(function(res){
      if(!res.ok){ if(btn) btn.disabled=false; toast('处理失败，请重试',true); return; }
      toast('已处理，不再提醒');
      App.reloadMeta().then(function(){ Dashboard.refresh(); });
    });
  },
  // v1.35：点「处理」后该条付款提醒不再出现（日期/提前天数变更会生成新 key，可重新提醒）
  handlePayDue: function(btn,id,key){
    if(btn) btn.disabled=true;
    API.post('/api/records/pay-handled',{id:id,key:key||''}).then(function(res){
      if(!res.ok){ if(btn) btn.disabled=false; toast('处理失败，请重试',true); return; }
      toast('已处理，不再提醒');
      App.reloadMeta().then(function(){ Dashboard.refresh(); });
    });
  },
  // 只把「符合提醒要求」（提前天数窗口内、未过期、未处理）的期次放进看板
  dueGroups: function(rules, label, action){
    var html='';
    (rules||[]).filter(function(r){return r.enabled && !r.handled;}).forEach(function(r){
      var items=(r.due_items||[]).filter(function(it){
        return !it.notified && !it.expired && it.in_window;
      });
      items.forEach(function(it){
        var amt=Number(it.amount)||0;
        var cyc=r.cycle_type==='dates'?('设定日期（多次）· 本期 '+it.date):Dashboard.cycleText(r);
        var btn=action==='pay'
          ? '<button class="btn sm pay-btn" onclick="Dashboard.goPay(this,'+r.id+','+amt+',\''+it.date+'\',\''+it.key+'\')">去记账</button>'
          : '<button class="btn sm recv-btn" onclick="Receipt.open(this,'+r.id+',\''+it.key+'\')">收款处理</button>';
        html+='<div class="todo-group"><h3>'+label+' · '+esc(r.name)+'</h3>'+
          '<div class="todo-item"><div><div class="t1">'+esc(r.name)+' · 预计 '+it.date+
          (amt?' · '+money(amt):'')+'</div>'+
          '<div class="t2">'+(r.summary?esc(r.summary)+' · ':'')+cyc+
          (r.payer?' · 付款方：'+esc(r.payer):'')+(r.note?' · 备注：'+esc(r.note):'')+'</div></div>'+
          btn+'</div></div>';
      });
    });
    return html;
  },
  cycleText: function(r){
    if(r.cycle_type==='dates'){
      var ds=r.dates||[];
      return '设定日期（多次）'+(ds.length?'：'+ds.map(function(d){return d.pay_date+' '+money(d.amount);}).join('；'):'');
    }
    if(r.cycle_type==='specific') return '设定日期 '+r.specific_date;
    if(r.cycle_type==='yearly') return '每年 '+r.month+'月'+r.day+'号';
    if(r.cycle_type==='quarterly') return '每季度 '+r.day+'号';
    return '每月 '+r.day+'号';
  },
  // 点击「去记账」即视为本期已处理：先禁用按钮并落库，成功后才打开表单，杜绝重复记账
  goPay: function(btn, id, amount, date, key){
    if(!btn || btn.disabled) return;
    btn.disabled=true;
    API.post('/api/reminder/handled',{id:id,key:key||''}).then(function(res){
      if(!res.ok){
        btn.disabled=false;
        toast('处理失败，请重试');
        return;
      }
      Record.openForm(null, id, false, amount, date, key);
      App.reloadMeta().then(function(){ Dashboard.refresh(); });
    });
  },
  // v1.36：收款改为弹「收款处理」窗口填写实际收款日期，见 Receipt.open
  goReceive: function(btn, id, key){
    Receipt.open(btn, id, key);
  },
  nextDue: function(r){
    var now=new Date(), day=Number(r.day)||1, y=now.getFullYear(), m=now.getMonth();
    if(r.cycle_type==='yearly'){
      var mm=Number(r.month)||1;
      return y+'-'+String(mm).padStart(2,'0')+'-'+String(day).padStart(2,'0');
    }
    var d=new Date(y,m,day);
    if(d<new Date(y,m,now.getDate())) d=new Date(y,m+1,day);
    return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');
  }
};

/* ============ 记录管理 ============ */
var Record = {
  selected: {},
  openBatchId: null,     // v1.13：当前展开的变更清单
  batchSelected: {},     // v1.26：清单内勾选的记录 {batchId: {recordId:true}}
  activeTab: 'all',      // v1.14：'all' | 'list:<id>' | 'batches'
  currentId: null,
  filter: {},
  page: 1,
  pageSize: 20,
  pages: 1,
  filters: function(){
    return {
      date_from:DateSeg.read(document.getElementById('recFilterFrom')),
      date_to:DateSeg.read(document.getElementById('recFilterTo')),
      category_id:document.getElementById('recFilterCat').value,
      status:document.getElementById('recFilterStatus').value,
      payee:document.getElementById('recFilterPayee').value.trim(),
      keyword:document.getElementById('recFilterKw').value.trim()
    };
  },
  filterQs: function(){
    var f=Record.filters();
    return Object.keys(f).filter(function(k){return f[k];}).map(function(k){return k+'='+encodeURIComponent(f[k]);}).join('&');
  },
  checkDates: function(){
    return DateSeg.check([
      {el:document.getElementById('recFilterFrom'),label:'筛选起始日期'},
      {el:document.getElementById('recFilterTo'),label:'筛选结束日期'}
    ]);
  },
  load: function(){
    var chk=Record.checkDates();
    if(!chk.ok){ toast(chk.error,true); return; }
    var qs=Record.filterQs();
    Record.filter=Record.filters();
    Record.page=1;                     // 每次重新筛选回到第一页
    API.get('/api/records'+(qs?'?'+qs:'')).then(function(res){
      allRecords=res.records||[];
      Record.render();
    });
  },
  clearFilterFields: function(){
    DateSeg.set(document.getElementById('recFilterFrom'),'');
    DateSeg.set(document.getElementById('recFilterTo'),'');
    ['recFilterCat','recFilterStatus','recFilterPayee','recFilterKw'].forEach(function(id){
      var el=document.getElementById(id); if(el) el.value='';
    });
    DateSeg.syncAll();
  },
  resetFilter: function(){
    Record.clearFilterFields();
    Record.load();
  },
  exportXlsx: function(){
    var chk=Record.checkDates();
    if(!chk.ok){ toast(chk.error,true); return; }
    window.location.href='/api/export?type=records&'+Record.filterQs();
  },
  /* v1.35：列表「付款提醒」列：日期 + 剩余/逾期提示 */
  payDueCell: function(r){
    var d=r.pay_due_date||'';
    if(!d) return '<span class="muted">—</span>';
    var left=Math.round((new Date(d+'T00:00:00')-new Date(todayStr()+'T00:00:00'))/86400000);
    var ahead=Number(r.pay_due_ahead||0);
    var txt=left<0?('逾期 '+Math.abs(left)+' 天')
            :(left===0?'今天应付':(left<=ahead?('还有 '+left+' 天'):''));
    return '<span class="paydue-cell">'+esc(d)+
      (txt?' <span class="badge '+(left<0?'warn':'amber')+'">'+txt+'</span>':'')+'</span>';
  },
  render: function(){
    var total=allRecords.length;
    Record.pages=Math.max(1,Math.ceil(total/Record.pageSize));
    if(Record.page>Record.pages) Record.page=Record.pages;
    if(Record.page<1) Record.page=1;
    var start=(Record.page-1)*Record.pageSize;
    var rows=allRecords.slice(start,start+Record.pageSize);
    var body=document.getElementById('recBody');
    if(!rows.length){ body.innerHTML='<tr><td colspan="10" class="empty">没有符合条件的记录</td></tr>'; }
    else {
      body.innerHTML=rows.map(function(r){
        var dlines=(r.details||[]).map(function(d){return esc(d.description)+' '+money(d.amount);}).join('；');
        return '<tr ondblclick="Record.rowDblClick(event,'+r.id+')"><td><input type="checkbox" class="rowcheck" data-id="'+r.id+'" '+(Record.selected[r.id]?'checked':'')+' onchange="Record.select('+r.id+',this.checked)"></td>'+
          '<td><span class="badge '+r.status+'">'+STATUS[r.status]+'</span></td>'+
          '<td>'+r.date+'</td><td><b>'+esc(r.summary)+'</b>'+(dlines?'<div class="details-line">'+dlines+'</div>':'')+'</td>'+
          '<td><span class="tag">'+esc(r.category_name||'')+'</span></td><td>'+(esc(r.payee)||'<span class="muted">—</span>')+'</td>'+
          '<td class="num">'+money(r.amount)+'</td>'+
          '<td class="rec-note">'+(esc(r.note)||'<span class="muted">—</span>')+'</td>'+
          '<td>'+Record.payDueCell(r)+'</td>'+
          '<td class="act"><button class="btn sm" onclick="Record.openForm('+r.id+')">编辑</button> '+
          '<button class="btn sm" onclick="Record.cycleStatus('+r.id+')">状态</button></td></tr>';
      }).join('');
    }
    document.getElementById('recCount').textContent='('+total+')';
    document.getElementById('recTotalCount').textContent=total;
    document.getElementById('recTotalAmt').textContent=money(allRecords.reduce(function(a,r){return a+r.amount;},0));
    Record.renderPager(total,start,rows.length);
    Record.updateBatchBar();
    Columns.apply('records');
  },
  // v1.20：双击行任意位置打开编辑；勾选框与按钮上双击不触发
  rowDblClick: function(ev,id){
    var tag=ev&&ev.target&&ev.target.tagName;
    if(tag==='INPUT'||tag==='BUTTON'||tag==='SELECT') return;
    Record.openForm(id);
  },
  renderPager: function(total,start,shown){
    var ps=document.getElementById('recPageSize'); if(ps) ps.value=String(Record.pageSize);
    var info=document.getElementById('recPageInfo');
    if(info) info.textContent= total?('本页 '+(start+1)+'–'+(start+shown)+' 条 · 全部 '+total+' 条 · 第 '+Record.page+'/'+Record.pages+' 页'):'共 0 条';
    var nums=document.getElementById('recPageNums');
    if(nums){
      var list=[],last=0,html='';
      for(var i=1;i<=Record.pages;i++){ if(i===1||i===Record.pages||Math.abs(i-Record.page)<=2) list.push(i); }
      list.forEach(function(i){
        if(last && i-last>1) html+='<span class="pn gap">…</span>';
        html+='<button class="btn sm pn'+(i===Record.page?' cur':'')+'" onclick="Record.gotoPage('+i+')">'+i+'</button>';
        last=i;
      });
      nums.innerHTML=html;
    }
    var dis=function(id,on){var el=document.getElementById(id); if(el) el.disabled=on;};
    dis('pgFirst',Record.page<=1); dis('pgPrev',Record.page<=1);
    dis('pgNext',Record.page>=Record.pages); dis('pgLast',Record.page>=Record.pages);
  },
  gotoPage: function(p){
    p=Number(p)||1;
    if(p<1) p=1; if(p>Record.pages) p=Record.pages;
    if(p===Record.page) return;
    Record.page=p; Record.render();
  },
  changePageSize: function(v){
    var n=Number(v);
    Record.pageSize=(n===20||n===30||n===50)?n:20;
    Record.page=1; Record.render();
  },
  select: function(id,checked){ if(checked) Record.selected[id]=true; else delete Record.selected[id]; Record.updateBatchBar(); },
  toggleAll: function(checked){
    document.querySelectorAll('#recBody .rowcheck').forEach(function(c){
      c.checked=checked; var id=Number(c.dataset.id);
      if(checked) Record.selected[id]=true; else delete Record.selected[id];
    });
    Record.updateBatchBar();
  },
  clearSelection: function(){
    Record.selected={};
    document.querySelectorAll('#recBody .rowcheck').forEach(function(c){c.checked=false;});
    Record.updateBatchBar();
  },
  updateBatchBar: function(){
    // 先把当前页可见行的勾选状态同步进选择集，再按整个结果集计算合计；
    // 不可见（其它页）的已选记录不会被清掉，实现跨页批量变更。
    var recBody=document.getElementById('recBody');
    var boxes=recBody?recBody.querySelectorAll('.rowcheck'):[];
    Array.prototype.forEach.call(boxes,function(c){
      var id=Number(c.dataset.id);
      if(c.checked) Record.selected[id]=true; else delete Record.selected[id];
    });
    var valid={},ids=[];
    allRecords.forEach(function(r){ if(Record.selected[r.id]){ valid[r.id]=true; ids.push(r.id); } });
    Record.selected=valid;
    var bar=document.getElementById('batchBar');
    bar.classList.toggle('show', ids.length>0 && Record.activeTab!=='batches');
    document.getElementById('batchCount').textContent=ids.length;
    var sum=allRecords.filter(function(r){return Record.selected[r.id];}).reduce(function(a,r){return a+r.amount;},0);
    document.getElementById('batchSum').textContent='合计 '+money(sum);
    // 全选框只反映「当前页」是否已全部勾选
    var checked=0;
    Array.prototype.forEach.call(boxes,function(c){ if(c.checked) checked++; });
    document.getElementById('checkAll').checked = boxes.length>0 && checked===boxes.length;
  },
  applyBatch: function(){
    var ids=Object.keys(Record.selected).map(Number);
    var target=document.getElementById('batchTarget').value;
    if(!ids.length||!target) return;
    var sum=Record.selectedSum();
    var makeList=(target==='submitted');   // v1.14：只有「已提交」才生成清单
    var msg='确认将 '+ids.length+' 笔记录变更为「'+STATUS[target]+'」？';
    msg += makeList ? ('\n将同时生成清单「'+money(sum)+'」，记录本次一起勾选的 '+ids.length+' 笔。')
                    : '\n（仅变更为「已提交」时才生成批量变更清单）';
    if(!confirm(msg)) return;
    API.post('/api/status',{ids:ids,target:target,make_list:makeList,list_amount:sum}).then(function(res){
      if(res && res.error){ toast('变更失败：'+res.error,true); return; }
      var b=res.batch;
      toast('已变更 '+res.changed+' 笔'+(b?('，已生成清单「'+b.name+'」'):'')+
            (res.purged?('，自动清除 '+res.purged+' 份旧清单'):''));
      Record.selected={};
      if(b) Record.openBatchId=b.id;      // 生成后自动展开，方便立刻核对
      Record.load(); Dashboard.refresh(); Record.loadBatches();
    });
  },
  selectedSum: function(){
    return allRecords.filter(function(r){return Record.selected[r.id];})
      .reduce(function(a,r){return a+r.amount;},0);
  },
  /* ===== v1.35：勾选记录批量设置付款提醒日期 ===== */
  openPayReminder: function(){
    var ids=Object.keys(Record.selected).map(Number);
    if(!ids.length){ toast('请先勾选要设置提醒的记录',true); return; }
    document.getElementById('pdCount').textContent=ids.length;
    var first=allRecords.find(function(r){return r.id===ids[0];});
    DateSeg.set(document.getElementById('pdDate'), first&&first.pay_due_date?first.pay_due_date:'');
    document.getElementById('pdAhead').value=(first&&first.pay_due_ahead!=null)?first.pay_due_ahead:3;
    DateSeg.syncAll();
    document.getElementById('payDueModal').classList.add('show');
  },
  closePayReminder: function(){
    document.getElementById('payDueModal').classList.remove('show');
  },
  savePayReminder: function(){
    DateSeg.flushAll();
    var chk=DateSeg.check([{el:document.getElementById('pdDate'),label:'付款提醒日期',required:true}]);
    if(!chk.ok){ toast(chk.error,true); return; }
    var ahead=Number(document.getElementById('pdAhead').value);
    if(!(ahead>=0&&ahead<=365)){ toast('提前提醒天数请填 0-365',true); return; }
    Record._postPayReminder(DateSeg.read(document.getElementById('pdDate')), ahead);
  },
  clearPayReminder: function(){
    var ids=Object.keys(Record.selected).map(Number);
    if(!ids.length){ toast('请先勾选记录',true); return; }
    if(!confirm('确认清除这 '+ids.length+' 笔记录的付款提醒？')) return;
    Record._postPayReminder('', Number(document.getElementById('pdAhead').value)||3);
  },
  _postPayReminder: function(due,ahead){
    var ids=Object.keys(Record.selected).map(Number);
    API.post('/api/records/pay-reminder',{ids:ids,due_date:due,ahead_days:ahead}).then(function(res){
      if(!res||res.error){ toast((res&&res.error)||'设置失败',true); return; }
      toast(due?('已为 '+res.changed+' 笔记录设置付款提醒'):('已清除 '+res.cleared+' 笔记录的付款提醒'));
      Record.closePayReminder();
      Record.selected={};
      App.reloadMeta().then(function(){
        API.get('/api/records').then(function(rr){
          allRecords=rr.records||[];
          if(App.page==='records') Record.load(); else Dashboard.refresh();
        });
      });
    });
  },
  /* ===== v1.14：筛选条件下方的列表选择页签 ===== */
  loadLists: function(){
    return API.get('/api/saved-lists').then(function(res){
      SAVED_LISTS=res.lists||[];
      if(Record.activeTab.indexOf('list:')===0){
        var lid=Number(Record.activeTab.slice(5));
        if(!SAVED_LISTS.some(function(x){return x.id===lid;})) Record.activeTab='all';
      }
      Record.renderTabs();
    });
  },
  renderTabs: function(){
    var row=document.getElementById('listTabRow'); if(!row) return;
    var html='<div class="lt-tab'+(Record.activeTab==='all'?' active':'')+'" onclick="Record.switchTab(\'all\')">全部记录</div>';
    SAVED_LISTS.forEach(function(l){
      html+='<div class="lt-tab'+(Record.activeTab==='list:'+l.id?' active':'')+'">'+
        '<span class="lt-name" title="'+esc(Record.listSummary(l.filters))+'" onclick="Record.switchTab(\'list:'+l.id+'\')">'+esc(l.name)+'</span>'+
        '<button class="lt-x" title="重命名" onclick="Record.renameList('+l.id+')">✎</button>'+
        '<button class="lt-x" title="删除列表" onclick="Record.delList('+l.id+')">×</button>'+
      '</div>';
    });
    html+='<div class="lt-tab lt-batches'+(Record.activeTab==='batches'?' active':'')+'" onclick="Record.switchTab(\'batches\')">批量变更清单 <span class="lt-badge" id="ltBatchCount">'+(BATCHES.length||0)+'</span></div>';
    row.innerHTML=html;
    Record.showTabContent();
  },
  listSummary: function(f){
    f=f||{}; var parts=[];
    if(f.date_from) parts.push('从 '+f.date_from);
    if(f.date_to) parts.push('到 '+f.date_to);
    if(f.category_id){ var c=CATS.find(function(x){return String(x.id)===String(f.category_id);}); if(c) parts.push(c.name); }
    if(f.status) parts.push(STATUS[f.status]||f.status);
    if(f.payee) parts.push('收款公司:'+f.payee);
    if(f.keyword) parts.push('关键词:'+f.keyword);
    return parts.length?('筛选条件：'+parts.join('，')):'（无条件，即全部记录）';
  },
  showTabContent: function(){
    var bs=document.getElementById('batchSection'), rs=document.getElementById('recordSection');
    var isBatches=Record.activeTab==='batches';
    if(bs) bs.style.display=isBatches?'':'none';
    if(rs) rs.style.display=isBatches?'none':'';
    if(isBatches){ var bar=document.getElementById('batchBar'); if(bar) bar.classList.remove('show'); }
  },
  switchTab: function(tab){
    Record.activeTab=tab;
    if(tab==='batches'){
      Record.loadBatches(); Record.renderTabs();
      return;
    }
    if(tab==='all'){
      // v1.19：点「全部记录」页签时清空筛选条件，重新加载全部数据
      Record.clearFilterFields();
    }else if(tab.indexOf('list:')===0){
      var lid=Number(tab.slice(5));
      var l=SAVED_LISTS.find(function(x){return x.id===lid;});
      if(l) Record.applyListFilters(l.filters);
    }
    Record.renderTabs();
    Record.load();
  },
  applyListFilters: function(f){
    f=f||{};
    DateSeg.set(document.getElementById('recFilterFrom'),f.date_from||'');
    DateSeg.set(document.getElementById('recFilterTo'),f.date_to||'');
    var idMap={category_id:'recFilterCat',status:'recFilterStatus',payee:'recFilterPayee',keyword:'recFilterKw'};
    Object.keys(idMap).forEach(function(k){
      var el=document.getElementById(idMap[k]); if(el) el.value=f[k]||'';
    });
    DateSeg.syncAll();
  },
  saveCurrentList: function(){
    var chk=Record.checkDates();
    if(!chk.ok){ toast(chk.error,true); return; }
    var f=Record.filters();
    var name=prompt('给当前筛选结果起个列表名称（后续符合相同条件的新记录会自动进入该列表）：','');
    if(name===null) return;
    name=name.trim();
    if(!name){ toast('列表名称不能为空',true); return; }
    API.post('/api/saved-lists',{action:'add',name:name,filters:f}).then(function(res){
      if(res && res.error){ toast('保存失败：'+res.error,true); return; }
      return Record.loadLists().then(function(){
        Record.activeTab='list:'+res.id;
        Record.renderTabs(); Record.load();
        toast('已保存列表「'+name+'」');
      });
    });
  },
  renameList: function(id){
    var l=SAVED_LISTS.find(function(x){return x.id===id;}); if(!l) return;
    var name=prompt('修改列表名称：',l.name);
    if(name===null) return;
    name=name.trim();
    if(!name){ toast('列表名称不能为空',true); return; }
    API.post('/api/saved-lists',{action:'rename',id:id,name:name}).then(function(res){
      if(res && res.error){ toast('重命名失败：'+res.error,true); return; }
      Record.loadLists(); toast('已重命名为「'+name+'」');
    });
  },
  delList: function(id){
    var l=SAVED_LISTS.find(function(x){return x.id===id;}); if(!l) return;
    if(!confirm('确定删除列表「'+l.name+'」？只删除保存的筛选条件，不影响任何费用记录。')) return;
    API.del('/api/saved-lists?id='+id).then(function(){
      if(Record.activeTab==='list:'+id) Record.activeTab='all';
      Record.loadLists(); toast('列表已删除');
    });
  },
  loadBatches: function(){
    API.get('/api/batches').then(function(res){
      BATCHES=res.batches||[];
      // v1.26：清理已被删除清单的勾选状态
      var alive={}; BATCHES.forEach(function(b){alive[b.id]=true;});
      Object.keys(Record.batchSelected).forEach(function(k){ if(!alive[k]) delete Record.batchSelected[k]; });
      Record.renderBatches(); Record.renderTabs();
    });
  },
  renderBatches: function(){
    var box=document.getElementById('batchListBody'); if(!box) return;
    var cnt=document.getElementById('batchListCount');
    if(cnt) cnt.textContent='('+BATCHES.length+')';
    if(!BATCHES.length){
      box.innerHTML='<div class="bl-empty">暂无批量变更清单。勾选多条记录批量变更为「已提交」后，这里会自动生成一个以当时合计金额命名的清单；清单内记录后期再变更状态，清单会自动清除。</div>';
      return;
    }
    box.innerHTML=BATCHES.map(function(b){
      var open=Record.openBatchId===b.id;
      var picked=Record.batchSelected[b.id]||{};
      var items=b.items||[];
      var selCount=items.filter(function(it){return picked[it.record_id];}).length;
      var selSum=items.filter(function(it){return picked[it.record_id];}).reduce(function(a,it){return a+it.amount;},0);
      var rows=items.map(function(it){
        var rid=it.record_id;
        var checked=!!picked[rid];
        return '<tr'+(checked?' class="row-sel"':'')+'><td class="ck"><input type="checkbox" class="blcheck" data-bid="'+b.id+'" data-rid="'+rid+'"'+(checked?' checked':'')+' onchange="Record.batchSelect('+b.id+','+rid+',this.checked)"></td>'+
          '<td>'+esc(it.date)+'</td><td>'+esc(it.summary)+'</td>'+
          '<td><span class="tag">'+esc(it.category_name||'')+'</span></td>'+
          '<td>'+(esc(it.payee)||'<span class="muted">—</span>')+'</td>'+
          '<td class="num">'+money(it.amount)+'</td>'+
          '<td>'+(STATUS[it.from_status]||it.from_status||'—')+' → '+(STATUS[it.to_status]||it.to_status||'—')+'</td></tr>';
      }).join('');
      var allChecked=items.length>0 && items.every(function(it){return Record.batchSelected[b.id] && Record.batchSelected[b.id][it.record_id];});
      var toolbar='<div class="bl-toolbar">'+
        '<span class="bl-selinfo">已选 <b id="blSelCount_'+b.id+'">'+selCount+'</b> 笔 · 合计 <b id="blSelSum_'+b.id+'">'+money(selSum)+'</b></span>'+
        '<button class="btn primary sm" id="blDoneBtn_'+b.id+'" onclick="Record.markBatchDone('+b.id+')"'+(selCount?'':' disabled')+'>标为报销结束</button>'+
        '<span class="small muted">选中记录将变更为「报销结束」，该清单自动清除</span>'+
      '</div>';
      return '<div class="bl-item'+(open?' open':'')+'">'+
        '<div class="bl-head">'+
          '<div class="bl-name">'+esc(b.name)+'</div>'+
          '<div class="bl-meta">'+esc(b.created_at)+' · 共 '+b.item_count+' 笔 · 变更为「'+esc(STATUS[b.target_status]||b.target_status||'')+'」</div>'+
          '<div class="bl-acts">'+
            '<button class="btn sm" onclick="Record.toggleBatch('+b.id+')">'+(open?'收起明细':'查看记录')+'</button>'+
            '<button class="btn sm" onclick="Record.delBatch('+b.id+')">删除清单</button>'+
          '</div>'+
        '</div>'+
        (open?'<div class="bl-detail"><table><thead><tr><th style="width:34px"><input type="checkbox" class="blcheck-all" data-bid="'+b.id+'" '+(allChecked?'checked':'')+' onchange="Record.batchToggleAll('+b.id+',this.checked)"></th><th>费用发生日期</th><th>费用摘要</th><th>类别</th><th>收款公司</th><th class="num">金额</th><th>状态变更</th></tr></thead><tbody>'+
          (rows||'<tr><td colspan="7" class="empty">无记录</td></tr>')+'</tbody></table>'+
          toolbar+
          '<div class="total-bar"><span>清单名称即本次勾选时的合计金额，明细为当时的记录快照</span><span>合计 <b>'+money(b.amount)+'</b></span></div></div>':'')+
        '</div>';
    }).join('');
  },
  batchSel: function(id){ return Record.batchSelected[id]||(Record.batchSelected[id]={}); },
  batchSelect: function(bid,rid,checked){
    var s=Record.batchSel(bid);
    if(checked) s[rid]=true; else delete s[rid];
    Record.updateBatchTool(bid);
  },
  batchToggleAll: function(bid,checked){
    var b=BATCHES.find(function(x){return x.id===bid;}); if(!b) return;
    var s=Record.batchSel(bid);
    (b.items||[]).forEach(function(it){ if(checked) s[it.record_id]=true; else delete s[it.record_id]; });
    document.querySelectorAll('#batchListBody .blcheck[data-bid="'+bid+'"]').forEach(function(c){c.checked=checked;});
    Record.updateBatchTool(bid);
  },
  updateBatchTool: function(bid){
    var b=BATCHES.find(function(x){return x.id===bid;}); if(!b) return;
    var s=Record.batchSel(bid);
    var items=b.items||[];
    var sel=items.filter(function(it){return s[it.record_id];});
    var cntEl=document.getElementById('blSelCount_'+bid);
    var sumEl=document.getElementById('blSelSum_'+bid);
    var btnEl=document.getElementById('blDoneBtn_'+bid);
    if(cntEl) cntEl.textContent=sel.length;
    if(sumEl) sumEl.textContent=money(sel.reduce(function(a,it){return a+it.amount;},0));
    if(btnEl) btnEl.disabled=sel.length===0;
    var all=document.getElementById('batchListBody').querySelector('.blcheck-all[data-bid="'+bid+'"]');
    if(all) all.checked=items.length>0 && sel.length===items.length;
  },
  markBatchDone: function(bid){
    var b=BATCHES.find(function(x){return x.id===bid;}); if(!b) return;
    var s=Record.batchSel(bid);
    var ids=(b.items||[]).filter(function(it){return s[it.record_id];}).map(function(it){return it.record_id;});
    if(!ids.length){ toast('请先勾选要处理的记录',true); return; }
    var sum=(b.items||[]).filter(function(it){return s[it.record_id];}).reduce(function(a,it){return a+it.amount;},0);
    if(!confirm('确定将勾选的 '+ids.length+' 笔记录（合计 '+money(sum)+'）变更为「报销结束」？\n\n这笔清单将视为处理完毕、自动清除；其余未勾选记录不受影响。')) return;
    API.post('/api/status',{ids:ids,target:'done'}).then(function(res){
      if(res && res.error){ toast('变更失败：'+res.error,true); return; }
      toast('已将 '+res.changed+' 笔标为报销结束'+(res.purged?('，清单已自动清除'):''));
      if(Record.openBatchId===bid) Record.openBatchId=null;
      delete Record.batchSelected[bid];
      Record.loadBatches(); Record.load(); Dashboard.refresh();
    });
  },
  toggleBatch: function(id){
    Record.openBatchId=(Record.openBatchId===id?null:id);
    Record.renderBatches();
  },
  delBatch: function(id){
    if(!confirm('确定删除这个变更清单？只删除清单本身，不影响任何费用记录。')) return;
    API.del('/api/batches?id='+id).then(function(res){
      toast('清单已删除');
      if(Record.openBatchId===id) Record.openBatchId=null;
      delete Record.batchSelected[id];
      Record.loadBatches();
    });
  },
  cycleStatus: function(id){
    var r=allRecords.find(function(x){return x.id===id;}); if(!r) return;
    var keys=Object.keys(STATUS); var idx=keys.indexOf(r.status);
    var next=keys[(idx+1)%keys.length];
    API.post('/api/status',{ids:[id],target:next}).then(function(){
      toast('已变更为「'+STATUS[next]+'」'); Record.load(); Dashboard.refresh(); Record.loadBatches();
    });
  },
  fromDashboard: false,
  /* ===== v1.32：状态编辑权限 =====
     待报销 / 待回票：全部字段可编辑；其它状态：除「状态」外只可编辑「备注」。
     与 db.save_record 的后端锁定使用同一判定，前端只负责禁用控件与提示。 */
  EDITABLE_STATUS: ['pending','awaiting_invoice'],
  lockBaseStatus: null,
  applyFieldLock: function(curStatus){
    var locked = !!Record.lockBaseStatus
      && Record.EDITABLE_STATUS.indexOf(Record.lockBaseStatus)<0
      && Record.EDITABLE_STATUS.indexOf(curStatus)<0;
    var set=function(id,on){ var el=document.getElementById(id); if(el) el.disabled=on; };
    ['fCat','fSummary','fPayee','fAddDetail'].forEach(function(id){ set(id,locked); });
    var dt=document.getElementById('fDate');
    if(dt && dt._dsParts){ ['y','m','d'].forEach(function(k){ dt._dsParts[k].disabled=locked; }); }
    document.querySelectorAll('#fDetails .detail-row input, #fDetails .detail-row button').forEach(function(el){ el.disabled=locked; });
    var hint=document.getElementById('fLockHint');
    if(hint){
      hint.style.display=locked?'':'none';
      hint.textContent=locked?'当前状态仅可变更「报销状态」「备注」与「付款提醒」；如需编辑其它字段，请先把状态改为待报销或待回票。':'';
    }
    return locked;
  },
  onStatusChange: function(){
    Record.applyFieldLock(document.getElementById('fStatus').value);
    Record.renderAttachments();  // v1.34：状态变化时同步刷新附件删除按钮
  },
  /* ===== v1.34 附件：点文件名用系统默认程序打开，可打开所在目录、可删除（报销结束禁删） ===== */
  attFiles: [],
  fmtSize: function(n){
    n=Number(n)||0;
    if(n<1024) return n+' B';
    if(n<1024*1024) return (n/1024).toFixed(1)+' KB';
    return (n/1024/1024).toFixed(1)+' MB';
  },
  loadAttachments: function(id){
    var lab=document.getElementById('fAttUploadLabel');
    var list=document.getElementById('fAttList');
    var cnt=document.getElementById('fAttCount');
    if(!id){
      Record.attFiles=[];
      if(lab) lab.style.display='none';
      if(cnt) cnt.textContent='';
      if(list) list.innerHTML='<div class="att-empty">保存记录后即可上传附件</div>';
      return;
    }
    if(lab) lab.style.display='';
    API.get('/api/attachments?record_id='+id).then(function(res){
      Record.attFiles=res.files||[];
      Record.renderAttachments();
    });
  },
  renderAttachments: function(){
    var list=document.getElementById('fAttList');
    var cnt=document.getElementById('fAttCount');
    if(!list) return;
    var fs=Record.attFiles;
    if(cnt) cnt.textContent=fs.length?('共 '+fs.length+' 个'):'';
    if(!fs.length){ list.innerHTML='<div class="att-empty">暂无附件，点右上「+ 上传附件」添加（单个不超过 20MB）</div>'; return; }
    var st=document.getElementById('fStatus');
    var done=!!st && st.value==='done';   // v1.34：报销结束状态禁止删除附件
    list.innerHTML=fs.map(function(f){
      return '<div class="att-item">'+
        '<a class="att-name" title="点击用系统默认程序打开" onclick="Record.openAttachment('+f.id+')">'+esc(f.filename)+'</a>'+
        '<span class="att-size">'+Record.fmtSize(f.size)+'</span>'+
        '<button class="btn sm" title="打开附件所在目录（在资源管理器中选中该文件）" onclick="Record.locateAttachment('+f.id+')">打开目录</button>'+
        (done?'<span class="att-lock" title="报销结束状态不能删除附件">不可删除</span>'
             :'<button class="btn sm danger" title="删除附件" onclick="Record.deleteAttachment('+f.id+')">✕</button>')+
        '</div>';
    }).join('');
  },
  uploadFiles: function(input){
    var files=Array.prototype.slice.call(input.files||[]);
    input.value='';
    if(!files.length) return;
    if(!Record.currentId){ toast('请先保存记录再上传附件',true); return; }
    var rid=Record.currentId, done=0, fail=[];
    var next=function(){
      if(done>=files.length){
        toast('已上传 '+(files.length-fail.length)+' 个附件'+(fail.length?('，失败 '+fail.length+' 个：'+fail[0]):''),!!fail.length);
        Record.loadAttachments(rid);
        return;
      }
      var f=files[done];
      if(f.size>20*1024*1024){ fail.push(f.name+' 超过 20MB'); done++; next(); return; }
      var fr=new FileReader();
      fr.onload=function(){
        var b64=String(fr.result||'').split(',')[1]||'';
        API.post('/api/attachments/upload',{record_id:rid,name:f.name,data:b64}).then(function(res){
          if(!res.ok) fail.push(f.name+'：'+(res.error||'上传失败'));
          done++; next();
        }).catch(function(){ fail.push(f.name+'：上传失败'); done++; next(); });
      };
      fr.onerror=function(){ fail.push(f.name+'：读取失败'); done++; next(); };
      fr.readAsDataURL(f);
    };
    toast('正在上传 '+files.length+' 个附件…');
    next();
  },
  openAttachment: function(id){
    API.post('/api/attachments/open',{id:id}).then(function(res){
      if(!res.ok) toast(res.error||'打开失败',true);
      else toast('已用系统默认程序打开');
    });
  },
  locateAttachment: function(id){
    API.post('/api/attachments/locate',{id:id}).then(function(res){
      if(!res.ok) toast(res.error||'打开目录失败',true);
      else toast('已打开附件所在目录');
    });
  },
  deleteAttachment: function(id){
    var st=document.getElementById('fStatus');
    if(st && st.value==='done'){ toast('报销结束状态不能删除附件',true); return; }
    var f=Record.attFiles.find(function(x){return x.id===id;});
    if(!confirm('确认删除附件「'+(f?f.filename:'')+'」？')) return;
    API.del('/api/attachments?id='+id).then(function(res){
      if(!res.ok){ toast(res.error||'删除失败',true); return; }
      toast('已删除附件');
      Record.loadAttachments(Record.currentId);
    });
  },
  openForm: function(id, reminderId, fromDashboard, prefillAmount, prefillDate){
    Record.currentId=id||null;
    Record.fromDashboard=!!fromDashboard;
    var r=id?allRecords.find(function(x){return x.id===id;}):null;
    document.getElementById('recModalTitle').textContent=id?'编辑记录':'记一笔';
    // 仅待报销状态可删除；非待报销隐藏删除按钮
    var canDelete = !!r && r.status==='pending';
    document.getElementById('fDelete').style.display=canDelete?'':'none';
    DateSeg.set(document.getElementById('fDate'),r?r.date:todayStr());
    document.getElementById('fCat').value=r?r.category_id:(CATS[0]?CATS[0].id:'');
    document.getElementById('fSummary').value=r?r.summary:'';
    document.getElementById('fPayee').value=r?r.payee:'';
    document.getElementById('fNote').value=r?r.note:'';
    DateSeg.set(document.getElementById('fPayDue'), r?(r.pay_due_date||''):'');
    document.getElementById('fPayDueAhead').value=(r&&r.pay_due_ahead!=null)?r.pay_due_ahead:3;
    document.getElementById('fStatus').value=r?r.status:'pending';
    var rem=null;
    if(!r && reminderId){
      rem=REMINDERS.find(function(x){return x.id===reminderId;})||null;
      if(rem){
        document.getElementById('fSummary').value=rem.summary||rem.name;
        if(rem.category_id) document.getElementById('fCat').value=rem.category_id;
        if(prefillDate) DateSeg.set(document.getElementById('fDate'),prefillDate);
      }
    }
    document.getElementById('fDetails').innerHTML='';
    var details=r&&r.details&&r.details.length?r.details:[{description:'',amount:''}];
    // 从周期提醒去记账：把当期付款金额预填到明细
    if(!r && rem && prefillAmount!=null){
      details=[{description:rem.summary||rem.name, amount:Number(prefillAmount)||0}];
    }
    details.forEach(function(d){ Record.addDetail(d.description,d.amount); });
    Record.updateFormTotal();
    Record.lockBaseStatus = r ? r.status : null;
    Record.applyFieldLock(document.getElementById('fStatus').value);  // v1.32：按状态锁定字段
    Record.loadAttachments(id);  // v1.33：本条记录的附件
    OpHistory.load('rec', id);   // v1.30：底部展示本条记录变更历史
    document.getElementById('fSuggest').classList.remove('show');
    DateSeg.syncAll();
    document.getElementById('recModal').classList.add('show');
  },
  closeForm: function(){
    document.getElementById('recModal').classList.remove('show');
    if(App.page==='dashboard') Dashboard.refresh();
  },
  addDetail: function(desc,amount){
    var div=document.createElement('div'); div.className='detail-row';
    div.innerHTML='<input placeholder="花了什么" value="'+esc(desc||'')+'">'+
      '<input type="number" step="0.01" placeholder="金额" value="'+(amount==null?'':amount)+'" oninput="Record.updateFormTotal()">'+
      '<button class="btn sm danger" onclick="this.parentNode.remove();Record.updateFormTotal()">✕</button>';
    document.getElementById('fDetails').appendChild(div);
  },
  updateFormTotal: function(){
    var sum=0;
    document.querySelectorAll('#fDetails .detail-row input[type=number]').forEach(function(i){ sum+=Number(i.value)||0; });
    document.getElementById('fTotal').textContent=money(sum);
  },
  save: function(){
    DateSeg.flushAll();              // 兜底：先让隐藏 input 与三段完全一致
    var chk=DateSeg.check([{el:document.getElementById('fDate'),label:'费用发生日期',required:true},
                           {el:document.getElementById('fPayDue'),label:'付款提醒日期',required:false}]);
    if(!chk.ok){ toast(chk.error,true); return; }
    var summary=document.getElementById('fSummary').value.trim();
    if(!summary){ toast('请填写费用摘要'); return; }
    var details=[];
    document.querySelectorAll('#fDetails .detail-row').forEach(function(row){
      var inputs=row.querySelectorAll('input');
      details.push({description:inputs[0].value.trim(),amount:Number(inputs[1].value)||0});
    });
    var body={
      date:DateSeg.read(document.getElementById('fDate'))||todayStr(),
      summary:summary,
      category_id:Number(document.getElementById('fCat').value),
      payee:document.getElementById('fPayee').value.trim(),
      note:document.getElementById('fNote').value.trim(),
      status:document.getElementById('fStatus').value,
      pay_due_date:DateSeg.read(document.getElementById('fPayDue'))||'',
      pay_due_ahead:Number(document.getElementById('fPayDueAhead').value)||0,
      details:details
    };
    if(Record.currentId) body.id=Record.currentId;
    var fromDash=Record.fromDashboard; Record.fromDashboard=false;
    var savedStatus=body.status;
    API.post('/api/records',body).then(function(res){
      if(res.error){ toast('保存失败：'+res.error); return; }
      toast('已保存'); Record.closeForm();
      var afterSave=function(){
        App.reloadMeta().then(function(){
          App.fillCats();
          API.get('/api/records').then(function(rr){
            allRecords=rr.records||[];
            if(App.page==='records') Record.load();   // 在记录页按当前筛选重载，保持分页
            else Dashboard.refresh();
            // 从看板处理且状态已离开待报销 → 自动打开下一条待报销
            if(fromDash && savedStatus!=='pending'){
              var next=allRecords.find(function(x){return x.status==='pending';});
              if(next){ setTimeout(function(){ Record.openForm(next.id,null,true); },150); }
              else toast('待报销记录已全部处理完 ✓');
            }
          });
        });
      };
      // 周期提醒已在点击「去记账」时立即标记为已处理，这里只刷新数据
      afterSave();
    });
  },
  deleteCurrent: function(){
    if(!Record.currentId) return;
    if(!confirm('确认删除这条记录？删除后会放入回收站，可随时恢复。')) return;
    API.del('/api/records?id='+Record.currentId).then(function(res){
      if(!res.ok){ toast(res.msg||'无法删除'); return; }
      toast(res.msg||'已删除'); Record.closeForm(); Record.load(); Dashboard.refresh();
      App.reloadMeta();
    });
  }
};


/* ============ 回收站（v1.12：记录 / 周期付款 / 收款 统一，可勾选批量清除） ============ */
var Trash = {
  items: [],
  selected: {},
  key: function(it){ return it.kind+':'+it.id; },
  find: function(k){ return Trash.items.find(function(it){return Trash.key(it)===k;}); },
  load: function(){
    API.get('/api/trash').then(function(res){
      var items=[];
      (res.records||[]).forEach(function(r){
        var bits=[r.date];
        if(r.category_name) bits.push(r.category_name);
        if(r.payee) bits.push('收款公司：'+r.payee);
        bits.push('金额 '+money(r.amount));
        bits.push('状态：'+(STATUS[r.status]||r.status));
        items.push({kind:'record',label:'费用记录',id:r.id,name:r.summary,
                    desc:bits.join(' · '),deleted_at:r.deleted_at||''});
      });
      (res.rules||[]).forEach(function(r){
        items.push({kind:r.kind,label:(r.kind==='reminder'?'周期付款':'收款合同'),
                    id:r.id,name:r.name,desc:r.desc||'周期规则',deleted_at:r.deleted_at||''});
      });
      items.sort(function(a,b){
        return String(b.deleted_at).localeCompare(String(a.deleted_at)) || (b.id-a.id);
      });
      Trash.items=items;
      var valid={};
      items.forEach(function(it){ if(Trash.selected[Trash.key(it)]) valid[Trash.key(it)]=true; });
      Trash.selected=valid;
      document.getElementById('trashCount').textContent='('+items.length+')';
      App.updateTrashBadge(items.length);
      document.getElementById('trashBody').innerHTML=items.length?items.map(function(it){
        var k=Trash.key(it);
        return '<tr><td><input type="checkbox" class="trashcheck" data-key="'+esc(k)+'" '+(Trash.selected[k]?'checked':'')+' onchange="Trash.select(\''+k+'\',this.checked)"></td>'+
          '<td><span class="kind-tag '+it.kind+'">'+it.label+'</span></td>'+
          '<td><b>'+esc(it.name)+'</b></td><td class="small muted">'+esc(it.desc)+'</td>'+
          '<td class="small">'+esc((it.deleted_at||'').slice(0,16))+'</td>'+
          '<td class="act"><button class="btn sm" onclick="Trash.restoreOne(\''+k+'\')">恢复</button> '+
          '<button class="btn sm danger" onclick="Trash.purgeOne(\''+k+'\')">彻底删除</button></td></tr>';
      }).join(''):'<tr><td colspan="6" class="empty">回收站是空的</td></tr>';
      Trash.updateBar();
    });
  },
  selectedItems: function(){
    return Trash.items.filter(function(it){return Trash.selected[Trash.key(it)];})
      .map(function(it){return {kind:it.kind,id:it.id};});
  },
  select: function(k,checked){ if(checked) Trash.selected[k]=true; else delete Trash.selected[k]; Trash.updateBar(); },
  toggleAll: function(checked){
    Trash.items.forEach(function(it){ var k=Trash.key(it); if(checked) Trash.selected[k]=true; else delete Trash.selected[k]; });
    document.querySelectorAll('.trashcheck').forEach(function(c){ c.checked=checked; });
    Trash.updateBar();
  },
  clearSelection: function(){
    Trash.selected={};
    document.querySelectorAll('.trashcheck').forEach(function(c){c.checked=false;});
    Trash.updateBar();
  },
  updateBar: function(){
    var n=Trash.selectedItems().length;
    var cnt=document.getElementById('trashSelCount'); if(cnt) cnt.textContent=n;
    ['trashRestoreBtn','trashPurgeBtn'].forEach(function(id){ var b=document.getElementById(id); if(b) b.disabled=(n===0); });
    var pa=document.getElementById('trashPurgeAllBtn'); if(pa) pa.disabled=(Trash.items.length===0);
    var all=Trash.items.length>0 && n===Trash.items.length;
    ['trashCheckAll','trashCheckAllHead'].forEach(function(id){ var c=document.getElementById(id); if(c) c.checked=all; });
  },
  // 行内单条操作（含确认）
  restoreOne: function(k){
    var it=Trash.find(k); if(!it) return;
    if(!confirm('恢复「'+it.name+'」？恢复后会回到原来的列表。')) return;
    Trash.act([{kind:it.kind,id:it.id}],'restore');
  },
  purgeOne: function(k){
    var it=Trash.find(k); if(!it) return;
    if(!confirm('彻底删除「'+it.name+'」？此操作不可恢复！')) return;
    Trash.act([{kind:it.kind,id:it.id}],'purge');
  },
  restoreSelected: function(){
    var items=Trash.selectedItems(); if(!items.length) return;
    if(!confirm('恢复选中的 '+items.length+' 项？')) return;
    Trash.act(items,'restore');
  },
  purgeSelected: function(){
    var items=Trash.selectedItems(); if(!items.length) return;
    if(!confirm('彻底删除选中的 '+items.length+' 项？此操作不可恢复！')) return;
    Trash.act(items,'purge');
  },
  purgeAll: function(){
    var items=Trash.items.map(function(it){return {kind:it.kind,id:it.id};});
    if(!items.length) return;
    if(!confirm('清空回收站：将彻底删除全部 '+items.length+' 项，此操作不可恢复！')) return;
    Trash.act(items,'purge');
  },
  act: function(items,action){
    API.post('/api/trash/'+action,{items:items}).then(function(res){
      if(!res.ok){ toast(res.msg||'操作失败',true); return; }
      toast(action==='restore'?('已恢复 '+res.changed+' 项'):('已彻底删除 '+res.changed+' 项'));
      Trash.selected={};
      Trash.load();
      App.reloadMeta().then(function(){
        if(App.page==='records') Record.load();
        if(App.page==='cycle') Cycle.render();
        if(App.page==='receivable') Receive.render();
        Dashboard.refresh();
      });
    });
  },
  // 兼容保留：费用记录单条恢复 / 彻底删除（旧接口）
  restore: function(id){
    if(!confirm('恢复这条记录？恢复后会回到费用记录列表。')) return;
    API.post('/api/records/restore',{id:id}).then(function(res){
      if(!res.ok){ toast(res.msg||'恢复失败'); return; }
      toast(res.msg||'已恢复'); Trash.load(); Dashboard.refresh();
      if(App.page==='records') Record.load();
      App.reloadMeta();
    });
  },
  purge: function(id){
    if(!confirm('彻底删除这条记录？此操作不可恢复！')) return;
    API.post('/api/records/purge',{id:id}).then(function(res){
      if(!res.ok){ toast(res.msg||'删除失败'); return; }
      toast(res.msg||'已彻底删除'); Trash.load(); App.reloadMeta();
    });
  }
};

/* ============ 费用摘要联想 ============ */
(function(){
  var input=document.getElementById('fSummary');
  var list=document.getElementById('fSuggest');
  function render(){
    var q=input.value.trim().toLowerCase();
    if(!q){ list.classList.remove('show'); return; }
    var matches=WORDS.filter(function(w){ return w.word.toLowerCase().indexOf(q)>=0; }).slice(0,8);
    if(!matches.length){ list.classList.remove('show'); return; }
    list.innerHTML=matches.map(function(w){
      var cat=CATS.find(function(c){return c.id===w.category_id;});
      return '<div data-word="'+esc(w.word)+'" data-cat="'+(w.category_id||'')+'"><span>'+esc(w.word)+'</span><span class="muted small">'+esc(cat?cat.name:'')+'</span></div>';
    }).join('');
    list.classList.add('show');
    list.querySelectorAll('div').forEach(function(d){
      d.onmousedown=function(e){
        e.preventDefault();
        input.value=d.dataset.word;
        if(d.dataset.cat) document.getElementById('fCat').value=d.dataset.cat;
        list.classList.remove('show');
      };
    });
  }
  input.addEventListener('input',render);
  input.addEventListener('focus',render);
  input.addEventListener('blur',function(){ setTimeout(function(){list.classList.remove('show');},150); });
})();

/* ============ 报表（v1.25：去掉收款公司与状态分析，新增趋势图与费用摘要分析） ============ */
var Report = {
  refreshed:false,
  refresh: function(){
    document.getElementById('rYear').innerHTML=App.yearList(2,1).map(function(y){return '<option>'+y+'</option>';}).join('');
    document.getElementById('rYear').value=String(new Date().getFullYear());
    document.getElementById('rCatYear').innerHTML='<option value="all">全部年份</option>'+App.yearList(2,1).map(function(y){return '<option>'+y+'</option>';}).join('');
    var st=document.getElementById('rpStatus');
    if(!st.options.length){
      st.innerHTML='<option value="">全部状态</option>'+Object.keys(STATUS).map(function(k){return '<option value="'+k+'">'+STATUS[k]+'</option>';}).join('');
    }
    var cat=document.getElementById('rpCat');
    if(cat.options.length<=1){
      cat.innerHTML='<option value="">全部类别</option>'+CATS.map(function(c){return '<option value="'+c.id+'">'+esc(c.name)+'</option>';}).join('');
    }
    Report.filterRun(); Report.annual(); Report.category(); Report.summary();
  },
  filterQs: function(){
    var q={};
    var df=DateSeg.read(document.getElementById('rpFrom'));
    var dt=DateSeg.read(document.getElementById('rpTo'));
    var status=document.getElementById('rpStatus').value;
    var cat=document.getElementById('rpCat').value;
    var summary=(document.getElementById('rpSummary').value||'').trim();
    if(df) q.date_from=df;
    if(dt) q.date_to=dt;
    if(status) q.status=status;
    if(cat) q.category_id=cat;
    if(summary) q.summary=encodeURIComponent(summary);
    return Object.keys(q).map(function(k){return k+'='+q[k];}).join('&');
  },
  recordsQs: function(){ return Report.filterQs(); },
  filterRun: function(){
    var qs=Report.recordsQs();
    return API.get('/api/records'+(qs?'?'+qs:'')).then(function(res){
      var list=res.records||[];
      document.getElementById('rpBody').innerHTML=list.map(function(r){
        return '<tr><td>'+r.date+'</td><td><b>'+esc(r.summary)+'</b></td>'+
          '<td><span class="tag">'+esc(r.category_name||'')+'</span></td>'+
          '<td><span class="badge '+r.status+'">'+(STATUS[r.status]||r.status)+'</span></td><td class="num">'+money(r.amount)+'</td></tr>';
      }).join('')||'<tr><td colspan="5" class="empty">没有符合条件的记录</td></tr>';
      document.getElementById('rpCount').textContent=list.length;
      document.getElementById('rpTotal').textContent=money(list.reduce(function(a,r){return a+r.amount;},0));
    });
  },
  filterReset: function(){
    DateSeg.set(document.getElementById('rpFrom'),'');
    DateSeg.set(document.getElementById('rpTo'),'');
    ['rpStatus','rpCat','rpSummary'].forEach(function(id){document.getElementById(id).value='';});
    Report.filterRun();
  },
  exportFilter: function(){ window.location.href='/api/export?type=filter&'+Report.filterQs(); },
  annual: function(){
    var year=Number(document.getElementById('rYear').value);
    var qs='date_from='+year+'-01-01&date_to='+year+'-12-31';
    API.get('/api/records?'+qs).then(function(res){
      var list=res.records||[];
      var months=[]; for(var i=1;i<=12;i++) months.push({n:i,amt:0,cnt:0});
      list.forEach(function(r){ var m=Number(r.date.slice(5,7)); if(m>=1&&m<=12){months[m-1].amt+=r.amount;months[m-1].cnt++;} });
      var html='',total=0,totalCnt=0;
      months.forEach(function(m){
        total+=m.amt; totalCnt+=m.cnt;
        html+='<tr><td>'+m.n+'月</td><td class="num">'+m.cnt+'</td><td class="num">'+money(m.amt)+'</td></tr>';
      });
      html+='<tr style="background:var(--brand);color:#fff;font-weight:600"><td>合计</td><td class="num">'+totalCnt+'</td><td class="num">'+money(total)+'</td></tr>';
      document.getElementById('annualBody').innerHTML=html;
      Report.barChart(months); Report.trendChart(months);
    });
  },
  category: function(){
    var year=document.getElementById('rCatYear').value;
    var qs=year==='all'?'':'?date_from='+year+'-01-01&date_to='+year+'-12-31';
    API.get('/api/records'+qs).then(function(res){
      var list=res.records||[];
      var by={}; list.forEach(function(r){ var k=r.category_name||'其他'; if(!by[k]) by[k]={n:0,a:0}; by[k].n++; by[k].a+=r.amount; });
      var total=list.reduce(function(a,r){return a+r.amount;},0);
      var arr=Object.keys(by).map(function(k){return {name:k,n:by[k].n,a:by[k].a};}).sort(function(a,b){return b.a-a.a;});
      document.getElementById('catBody').innerHTML=arr.map(function(x){
        var pct=total?x.a/total:0;
        return '<tr><td>'+esc(x.name)+'</td><td class="num">'+x.n+'</td><td class="num">'+money(x.a)+'</td><td class="num">'+(pct*100).toFixed(1)+'%</td><td><div class="bar-wrap"><div class="bar" style="width:'+(pct*100)+'%"></div></div></td></tr>';
      }).join('')||'<tr><td colspan="5" class="empty">暂无数据</td></tr>';
      Report.pieChart(arr,total);
    });
  },
  summary: function(){
    API.get('/api/records').then(function(res){
      var list=res.records||[];
      var by={};
      list.forEach(function(r){
        var k=r.summary||'(空白摘要)';
        if(!by[k]) by[k]={n:0,a:0,last:''};
        by[k].n++; by[k].a+=r.amount;
        if((r.date||'')>by[k].last) by[k].last=r.date||'';
      });
      var total=list.reduce(function(a,r){return a+r.amount;},0);
      var arr=Object.keys(by).map(function(k){return {name:k,n:by[k].n,a:by[k].a,last:by[k].last};}).sort(function(a,b){return b.a-a.a;});
      document.getElementById('sumBody').innerHTML=arr.map(function(x){
        var pct=total?x.a/total:0;
        return '<tr><td><b>'+esc(x.name)+'</b></td><td class="num">'+x.n+'</td><td class="num">'+money(x.a)+'</td>'+
          '<td class="num">'+(pct*100).toFixed(1)+'%</td><td>'+x.last+'</td>'+
          '<td class="num"><button class="btn sm" onclick="Report.drillSummary(this.dataset.sum)" data-sum="'+esc(x.name)+'">查看明细</button></td></tr>';
      }).join('')||'<tr><td colspan="6" class="empty">暂无数据</td></tr>';
    });
  },
  drillSummary: function(sum){
    // 点摘要 → 把摘要文字填入筛选汇总关键词并重新汇总，实现下钻
    if(sum==='(空白摘要)') sum='';
    document.getElementById('rpSummary').value=sum;
    Report.filterRun();
    var sec=document.getElementById('rpSummary').closest('.section');
    if(sec && sec.scrollIntoView) sec.scrollIntoView({behavior:'smooth',block:'start'});
  },
  barChart: function(months){
    var box=document.getElementById('annualChart'); if(!box) return;
    var max=Math.max.apply(null,months.map(function(m){return m.amt;}).concat([1]));
    var W=560,H=132,left=46,right=10,top=12,bottom=26;
    var cw=(W-left-right)/12, plotH=H-top-bottom;
    var html='<svg viewBox="0 0 '+W+' '+H+'" xmlns="http://www.w3.org/2000/svg">';
    for(var i=0;i<=4;i++){
      var y=top+plotH*i/4, val=max*(4-i)/4;
      html+='<line x1="'+left+'" y1="'+y+'" x2="'+(W-right)+'" y2="'+y+'" stroke="#e3e6eb" stroke-width="1"/>'+
            '<text x="'+(left-6)+'" y="'+(y+3)+'" text-anchor="end" font-size="9" fill="#6b7280">'+
            (val>=10000?(val/10000).toFixed(1)+'万':Math.round(val))+'</text>';
    }
    months.forEach(function(m,i){
      var h=m.amt>0?Math.max(2,(m.amt/max)*plotH):0;
      var x=left+i*cw+cw*0.22, w=cw*0.56, y=H-bottom-h;
      if(h>0){
        html+='<rect x="'+x.toFixed(1)+'" y="'+y.toFixed(1)+'" width="'+w.toFixed(1)+'" height="'+h.toFixed(1)+'" rx="2" fill="#2563eb"><title>'+m.n+'月 '+money(m.amt)+'</title></rect>';
      }
      html+='<text x="'+(left+i*cw+cw/2).toFixed(1)+'" y="'+(H-9)+'" text-anchor="middle" font-size="9" fill="#6b7280">'+m.n+'月</text>';
    });
    box.innerHTML=html+'</svg>';
  },
  trendChart: function(months){
    var box=document.getElementById('annualTrend'); if(!box) return;
    var max=Math.max.apply(null,months.map(function(m){return m.amt;}).concat([1]));
    var W=560,H=132,left=46,right=10,top=12,bottom=26, plotH=H-top-bottom, plotW=W-left-right;
    var pts=months.map(function(m,i){ return {x:left+(plotW*i/11), y:H-bottom-(m.amt/max)*plotH, m:m}; });
    var html='<svg viewBox="0 0 '+W+' '+H+'" xmlns="http://www.w3.org/2000/svg">';
    for(var i=0;i<=4;i++){
      var y=top+plotH*i/4, val=max*(4-i)/4;
      html+='<line x1="'+left+'" y1="'+y+'" x2="'+(W-right)+'" y2="'+y+'" stroke="#e3e6eb" stroke-width="1"/>'+
            '<text x="'+(left-6)+'" y="'+(y+3)+'" text-anchor="end" font-size="9" fill="#6b7280">'+
            (val>=10000?(val/10000).toFixed(1)+'万':Math.round(val))+'</text>';
    }
    var line=pts.map(function(p,i){return (i?'L':'M')+' '+p.x.toFixed(1)+' '+p.y.toFixed(1);}).join(' ');
    html+='<path d="'+line+' L '+pts[pts.length-1].x.toFixed(1)+' '+(H-bottom)+' L '+pts[0].x.toFixed(1)+' '+(H-bottom)+' Z" fill="rgba(37,99,235,.10)" stroke="none"/>';
    html+='<path d="'+line+'" fill="none" stroke="#2563eb" stroke-width="2" stroke-linejoin="round"/>';
    pts.forEach(function(p){
      html+='<circle cx="'+p.x.toFixed(1)+'" cy="'+p.y.toFixed(1)+'" r="2.6" fill="#2563eb"><title>'+p.m.n+'月 '+money(p.m.amt)+'</title></circle>';
      html+='<text x="'+p.x.toFixed(1)+'" y="'+(H-9)+'" text-anchor="middle" font-size="9" fill="#6b7280">'+p.m.n+'月</text>';
    });
    box.innerHTML=html+'</svg>';
  },
  pieChart: function(arr,total){
    var box=document.getElementById('catChart'); if(!box) return;
    if(!arr.length||!total){ box.innerHTML='<div class="chart-empty">暂无数据</div>'; return; }
    var colors=['#2563eb','#16a34a','#d97706','#dc2626','#7c3aed','#0891b2','#db2777','#65a30d','#ea580c','#4f46e5',
                '#0d9488','#ca8a04','#9333ea','#0284c7','#be123c','#3f6212','#b45309','#1e40af','#6d28d9','#047857'];
    var cx=68,cy=62,r=52;
    var html='<div class="pie-wrap"><svg viewBox="0 0 136 124" xmlns="http://www.w3.org/2000/svg">';
    if(arr.length===1){
      html+='<circle cx="'+cx+'" cy="'+cy+'" r="'+r+'" fill="'+colors[0]+'"><title>'+esc(arr[0].name)+' '+money(arr[0].a)+'</title></circle>';
    } else {
      var start=-Math.PI/2;
      arr.forEach(function(x,i){
        var ang=(x.a/total)*Math.PI*2, end=start+ang;
        var x1=cx+r*Math.cos(start), y1=cy+r*Math.sin(start);
        var x2=cx+r*Math.cos(end), y2=cy+r*Math.sin(end);
        var large=ang>Math.PI?1:0;
        html+='<path d="M '+cx+' '+cy+' L '+x1.toFixed(2)+' '+y1.toFixed(2)+' A '+r+' '+r+' 0 '+large+' 1 '+x2.toFixed(2)+' '+y2.toFixed(2)+' Z" '+
              'fill="'+colors[i%colors.length]+'" stroke="#fff" stroke-width="1"><title>'+esc(x.name)+' '+money(x.a)+'</title></path>';
        start=end;
      });
    }
    html+='</svg><div class="chart-legend">'+arr.map(function(x,i){
      return '<span><i style="background:'+colors[i%colors.length]+'"></i>'+esc(x.name)+' '+(total?(x.a/total*100).toFixed(1):0)+'%</span>';
    }).join('')+'</div></div>';
    box.innerHTML=html;
  },
  exportAnnual: function(){ window.location.href='/api/export?type=annual&year='+document.getElementById('rYear').value; },
  exportCategory: function(){ window.location.href='/api/export?type=category&year='+document.getElementById('rCatYear').value; },
  exportSummary: function(){ window.location.href='/api/export?type=summary'; }
};

/* ============ 设置（v1.12：常用词库支持选择性 / 全选 / 逐个删除） ============ */
var Settings = {
  selectedWords: {},
  refresh: function(){
    Settings.words();
    API.get('/api/stats').then(function(s){document.getElementById('dbPath').textContent='data/ledger.db（'+(s.db_size/1024).toFixed(1)+' KB）';});
    API.get('/api/config').then(function(c){
      var on=document.getElementById('autoBackupOn'), t=document.getElementById('autoBackupTime'), st=document.getElementById('autoBackupStatus');
      if(on) on.checked=!!c.auto_backup_on;
      if(t) t.value=c.auto_backup_time||'09:00';
      if(st) st.textContent=c.auto_backup_last?('上次自动备份：'+c.auto_backup_last):'尚未自动备份';
    });
  },
  saveAutoBackup: function(){
    var on=document.getElementById('autoBackupOn').checked;
    var t=document.getElementById('autoBackupTime').value||'09:00';
    API.post('/api/config',{auto_backup_on:on,auto_backup_time:t}).then(function(r){
      if(!r.ok){ toast(r.msg||'保存失败',true); return; }
      toast(on?('已开启每天 '+t+' 自动备份'):'已关闭自动备份');
    });
  },
  importBackup: function(input){
    var f=input.files&&input.files[0]; if(!f) return;
    if(!confirm('导入备份会用备份文件覆盖当前全部数据！\n（导入前系统会自动备份当前数据，可在备份目录找回）\n\n确定继续导入「'+f.name+'」？')){ input.value=''; return; }
    var reader=new FileReader();
    reader.onload=function(){
      var b64=String(reader.result).split(',')[1]||'';
      toast('正在导入备份…');
      API.post('/api/import-backup',{data:b64,filename:f.name}).then(function(r){
        input.value='';
        if(!r.ok){ toast(r.msg||'导入失败',true); return; }
        toast(r.msg||'导入成功');
        App.reloadMeta().then(function(){ Settings.refresh(); Dashboard.refresh(); Record.load(); Asset.load(); });
      }).catch(function(){ input.value=''; toast('导入失败：网络错误',true); });
    };
    reader.onerror=function(){ input.value=''; toast('读取文件失败',true); };
    reader.readAsDataURL(f);
  },
  words: function(){
    var valid={};
    WORDS.forEach(function(w){ if(Settings.selectedWords[w.id]) valid[w.id]=true; });
    Settings.selectedWords=valid;
    document.getElementById('wordList').innerHTML=WORDS.length?
      WORDS.map(function(w){ var c=CATS.find(function(x){return x.id===w.category_id;});
        return '<span class="chip word-chip"><input type="checkbox" class="wordcheck" data-id="'+w.id+'" '+(Settings.selectedWords[w.id]?'checked':'')+' onchange="Settings.selectWord('+w.id+',this.checked)">'+
          esc(w.word)+(c?' <span class="muted">'+esc(c.name)+'</span>':'')+
          ' <button type="button" title="删除这个词" onclick="Settings.delWord('+w.id+')">×</button></span>';
      }).join(''):'<div class="muted small">暂无常用词，记账时会自动沉淀</div>';
    Settings.updateWordBar();
  },
  selectedWordIds: function(){
    return WORDS.filter(function(w){return Settings.selectedWords[w.id];}).map(function(w){return w.id;});
  },
  updateWordBar: function(){
    var n=Settings.selectedWordIds().length;
    var cnt=document.getElementById('wordSelCount'); if(cnt) cnt.textContent=n;
    var del=document.getElementById('wordDelBtn'); if(del) del.disabled=(n===0);
    var all=document.getElementById('wordCheckAll');
    if(all) all.checked=WORDS.length>0 && n===WORDS.length;
  },
  selectWord: function(id,checked){ if(checked) Settings.selectedWords[id]=true; else delete Settings.selectedWords[id]; Settings.updateWordBar(); },
  toggleAllWords: function(checked){
    Settings.selectedWords={};
    if(checked) WORDS.forEach(function(w){ Settings.selectedWords[w.id]=true; });
    document.querySelectorAll('.wordcheck').forEach(function(c){ c.checked=checked; });
    Settings.updateWordBar();
  },
  clearWordSelection: function(){
    Settings.selectedWords={};
    document.querySelectorAll('.wordcheck').forEach(function(c){ c.checked=false; });
    Settings.updateWordBar();
  },
  delSelectedWords: function(){
    var ids=Settings.selectedWordIds(); if(!ids.length) return;
    if(!confirm('删除选中的 '+ids.length+' 个常用词？')) return;
    API.post('/api/summary-word/delete',{ids:ids}).then(function(res){
      if(!res.ok){ toast('删除失败',true); return; }
      toast('已删除 '+res.changed+' 个常用词');
      Settings.selectedWords={};
      App.reloadMeta().then(function(){ Settings.words(); });
    });
  },
  addWord: function(){ document.getElementById('wWord').value=''; document.getElementById('wordModal').classList.add('show'); },
  closeWord: function(){ document.getElementById('wordModal').classList.remove('show'); },
  saveWord: function(){
    var w=document.getElementById('wWord').value.trim(); if(!w){toast('请输入摘要词');return;}
    API.post('/api/summary-word',{word:w,category_id:Number(document.getElementById('wCat').value)}).then(function(){
      toast('已添加'); Settings.closeWord(); App.reloadMeta().then(function(){App.fillCats();Settings.words();});
    });
  },
  delWord: function(id){
    API.del('/api/summary-word?id='+id).then(function(){
      delete Settings.selectedWords[id];
      App.reloadMeta().then(function(){ Settings.words(); });
    });
  },
  openReset: function(){
    var c=document.getElementById('resetConfirmChk'), t=document.getElementById('resetConfirmText'), r=document.getElementById('resetResult');
    if(c) c.checked=false;
    if(t) t.value='';
    if(r) r.textContent='';
    Settings.updateResetBtn();
    document.getElementById('resetModal').classList.add('show');
  },
  closeReset: function(){ document.getElementById('resetModal').classList.remove('show'); },
  updateResetBtn: function(){
    var c=document.getElementById('resetConfirmChk'), t=document.getElementById('resetConfirmText'), b=document.getElementById('resetGoBtn');
    if(!c||!t||!b) return;
    b.disabled = !(c.checked && t.value.trim()==='初始化');
  },
  doReset: function(){
    var b=document.getElementById('resetGoBtn');
    if(!b || b.disabled) return;
    b.disabled=true; b.textContent='正在初始化…';
    API.post('/api/reset-data',{confirm:true}).then(function(r){
      if(!r.ok){ toast('初始化失败：'+(r.msg||'未知原因'),true); return; }
      var cl=r.cleared||{};
      var parts=Object.keys(cl).map(function(k){return k+' '+cl[k]+' 条';}).join('、');
      var el=document.getElementById('resetResult');
      if(el) el.textContent='已清空 '+parts+'；备份：'+(r.backup||'—');
      Settings.closeReset();
      toast('初始化完成，可从「导入备份」恢复数据');
      App.reloadMeta().then(function(){ App.fillCats(); App.fillStatusSelects(); App.go(App.page); });
    }).catch(function(e){ toast('初始化失败：'+e.message,true); }).then(function(){
      if(b) b.textContent='确认初始化';
      Settings.updateResetBtn();
    });
  },
  backup: function(){ API.post('/api/backup').then(function(r){ toast(r.ok?'备份成功':'备份失败：'+r.msg); }); },
  openBackups: function(){ API.get('/api/open-folder'); }
};

/* ============ 规则列表渲染（周期付款 / 收款共用） ============ */
function ruleStatus(r){
  if(r.handled) return '<span class="badge green">本周期已处理</span>';
  if(!r.enabled) return '<span class="muted small">已停用</span>';
  if(r.in_window) return '<span class="badge amber">待提醒</span>';
  return '<span class="badge quiet">未到提醒期</span>';
}
function ruleContract(r){
  var cs=String(r.contract_start||'').trim(), ce=String(r.contract_end||'').trim();
  if(!cs && !ce) return '';
  // 只填了开始日期也要显示，避免用户误以为「合同日期保存后就没了」
  var left=r.contract_days_left, tail;
  if(ce){
    tail=left==null?'':(left<0?(' · <span style="color:var(--red)">已到期 '+Math.abs(left)+' 天</span>'):(' · 距到期 '+left+' 天'));
  }else{
    tail=' · <span class="muted">未填到期日，暂不启用到期提醒</span>';
  }
  return '<div class="contract-line">合同有效期：'+esc(cs||'—')+' ~ '+esc(ce||'—')+
    ' · 提前'+(r.contract_ahead_days||0)+'天提醒'+tail+'</div>';
}
function renderRuleList(list, countId, listId, uiName, withCat){
  document.getElementById(countId).textContent='('+list.length+')';
  var verb=withCat?'付款':'收款';
  document.getElementById(listId).innerHTML=list.length?list.map(function(r){
    var cat=withCat?CATS.find(function(c){return c.id===r.category_id;}):null;
    var doneCnt=withCat?0:RECEIPTS.filter(function(x){return x.rule_id===r.id;}).length;
    return '<div class="todo-item"><div><div class="t1">'+esc(r.name)+' '+
      (withCat?'<span class="tag">'+(cat?esc(cat.name):'')+'</span> ':'')+
      (r.payer?'<span class="tag">'+esc(r.payer)+'</span> ':'')+
      (doneCnt?'<span class="tag">已收'+doneCnt+'期</span> ':'')+ruleStatus(r)+'</div>'+
      '<div class="t2">'+Dashboard.cycleText(r)+' · 下次'+verb+' '+(r.next_due||'—')+
      ' · 提前'+r.ahead_days+'天'+
      (r.cycle_type!=='dates' && r.amount?' · '+verb+'金额 '+money(r.amount):'')+
      (r.summary?' · 预填摘要：'+esc(r.summary):'')+(r.note?' · 备注：'+esc(r.note):'')+'</div>'+
      ruleContract(r)+'</div>'+
      '<div><button class="btn sm" onclick="'+uiName+'.openForm('+r.id+')">编辑</button> '+
      (withCat?'':'<button class="btn sm" onclick="Receipt.open(null,'+r.id+')">收款处理</button> ')+
      '<button class="btn sm danger" onclick="'+uiName+'.del('+r.id+')">删除</button></div></div>';
  }).join(''):'<div class="muted small">暂无'+(withCat?'周期任务':'收款合同')+'，点右上按钮添加。</div>';
  if(!withCat && typeof Receipt!=='undefined') Receipt.render();
}

/* ============ 周期付款 / 收款规则表单（共用工厂） ============ */
function makeRule(cfg){
  var q=function(s){return document.getElementById(cfg.p+s);};
  var ui={
    currentId:null,
    render:function(){ renderRuleList(cfg.list(),cfg.countId,cfg.listId,cfg.uiName,cfg.withCat); },
    openForm:function(id){
      ui.currentId=id||null;
      var r=id?cfg.list().find(function(x){return x.id===id;}):null;
      document.getElementById(cfg.titleId).textContent=id?cfg.editTitle:cfg.addTitle;
      q('Name').value=r?r.name:'';
      if(cfg.withCat) q('Cat').value=r?(r.category_id||''):'';
      else q('Payer').value=r?(r.payer||''):'';
      q('Summary').value=r?(r.summary||''):'';
      q('Note').value=r?(r.note||''):'';
      DateSeg.set(q('ContractStart'),r?(r.contract_start||''):'');
      DateSeg.set(q('ContractEnd'),r?(r.contract_end||''):'');
      q('ContractAhead').value=r&&r.contract_ahead_days!=null?r.contract_ahead_days:30;
      q('Cycle').value=r?r.cycle_type:'monthly';
      DateSeg.set(q('SpecificDate'),r?(r.specific_date||''):'');
      q('Amount').value=r?(r.amount||''):'';
      q('Day').value=r?r.day:1;
      q('Ahead').value=r&&r.ahead_days!=null?r.ahead_days:3;
      q('Month').value=r?r.month:1;
      q('Enabled').checked=r?!!r.enabled:true;
      q('Dates').innerHTML='';
      var ds=r&&r.dates&&r.dates.length?r.dates:[{pay_date:'',amount:''}];
      ds.forEach(function(d){ ui.addDateRow(d.pay_date,d.amount); });
      ui.toggleCycle();
      DateSeg.syncAll();
      OpHistory.load(cfg.p==='rm'?'rem':'rcv', id);   // v1.30：底部展示本条规则变更历史
      var modal=document.getElementById(cfg.modalId);
      modal.classList.add('show');
      // v1.12：每次打开都回到表单顶部（弹窗本体是滚动容器），
      // 新建时把光标放到第一个字段，保证「从上部打开、从第一条开始填写」。
      modal.scrollTop=0;
      var mb=modal.querySelector('.modal-b'); if(mb) mb.scrollTop=0;
      if(!id){ try{ q('Name').focus(); }catch(e){} }
    },
    closeForm:function(){ document.getElementById(cfg.modalId).classList.remove('show'); },
    toggleCycle:function(){
      var t=q('Cycle').value;
      q('MonthWrap').style.display=t==='yearly'?'':'none';
      q('SpecificWrap').style.display=t==='specific'?'':'none';
      q('DayWrap').style.display=(t==='specific'||t==='dates')?'none':'';
      q('AmountWrap').style.display=t==='dates'?'none':'';
      q('DatesWrap').style.display=t==='dates'?'':'none';
    },
    addDateRow:function(date,amount){
      var div=document.createElement('div'); div.className='date-row';
      div.innerHTML='<input type="date" value="'+esc(date||'')+'">'+
        '<input type="number" step="0.01" min="0" placeholder="金额" value="'+(amount==null?'':amount)+'">'+
        '<button type="button" class="btn sm danger" onclick="this.parentNode.remove()">✕</button>';
      q('Dates').appendChild(div);
      var di=div.querySelector('input[type=date]');
      DateSeg.enhance(di);
      if(date) DateSeg.set(di,date);   // 显式回显，不依赖原生 date input 的属性解析
    },
    save:function(){
      var name=q('Name').value.trim(); if(!name){toast('请输入'+cfg.nameLabel);return;}
      DateSeg.flushAll();              // 兜底：先让隐藏 input 与三段完全一致
      var cycle=q('Cycle').value;
      var verb=cfg.withCat?'付款':'收款';
      // 日期统一校验：任何一处填错（含 9月31日 这类不存在的日期）都不予保存，并报出原因
      var fields=[
        {el:q('ContractStart'),label:'合同开始日期'},
        {el:q('ContractEnd'),label:'合同到期日期'}
      ];
      if(cycle==='specific') fields.push({el:q('SpecificDate'),label:'具体'+verb+'日期',required:true});
      if(cycle==='dates'){
        var n=0;
        q('Dates').querySelectorAll('.date-row').forEach(function(row){
          var dv=row.querySelector('input.ds-orig'), pp=dv&&dv._dsParts;
          var filled=pp&&(pp.y.value||pp.m.value||pp.d.value);
          if(!filled) return;               // 全空行不校验（保存时本来就会被忽略）
          n++;
          fields.push({el:dv,label:'第'+n+'个'+verb+'日期'});
        });
      }
      var chk=DateSeg.check(fields);
      if(!chk.ok){ toast(chk.error,true); return; }
      var specificDate=cycle==='specific'?DateSeg.read(q('SpecificDate')):'';
      var dates=[];
      if(cycle==='dates'){
        q('Dates').querySelectorAll('.date-row').forEach(function(row){
          var dv=row.querySelector('input.ds-orig');
          var ai=row.querySelector('input[type=number]');
          var val=dv?DateSeg.read(dv):'';
          if(val) dates.push({date:val,amount:Number(ai?ai.value:0)||0});
        });
        if(!dates.length){ toast('请至少添加一个'+verb+'日期',true); return; }
      }
      var body={name:name,summary:q('Summary').value.trim(),note:q('Note').value.trim(),
        contract_start:DateSeg.read(q('ContractStart')),contract_end:DateSeg.read(q('ContractEnd')),
        contract_ahead_days:Number(q('ContractAhead').value)||0,
        cycle_type:cycle,specific_date:specificDate,
        amount:Number(q('Amount').value)||0,dates:dates,
        day:Number(q('Day').value)||1,ahead_days:Number(q('Ahead').value)||0,
        month:Number(q('Month').value)||1,enabled:q('Enabled').checked};
      if(cfg.withCat) body.category_id=Number(q('Cat').value)||0;
      else body.payer=q('Payer').value.trim();
      if(ui.currentId) body.id=ui.currentId;
      API.post(cfg.endpoint,body).then(function(res){
        if(res.error){toast('保存失败：'+res.error);return;}
        toast('已保存'); ui.closeForm();
        App.reloadMeta().then(function(){ App.fillCats(); ui.render(); Dashboard.refresh(); });
      });
    },
    del:function(id){
      if(!confirm('删除此'+(cfg.withCat?'周期任务':'收款合同')+'？删除后会进入回收站，可随时恢复。')) return;
      API.del(cfg.endpoint+'?id='+id).then(function(res){
        if(res && res.ok===false){ toast(res.msg||'删除失败',true); return; }
        toast('已移入回收站');
        App.reloadMeta().then(function(){ ui.render(); Dashboard.refresh(); });
      });
    }
  };
  return ui;
}

var Reminder = makeRule({
  p:'rm',modalId:'remModal',titleId:'remModalTitle',
  addTitle:'添加周期任务',editTitle:'编辑周期任务',
  nameLabel:'规则名称',uiName:'Reminder',withCat:true,
  countId:'cycleCount',listId:'cycleList',endpoint:'/api/reminder',
  list:function(){return REMINDERS;}
});
var Receive = makeRule({
  p:'rc',modalId:'rcvModal',titleId:'rcvModalTitle',
  addTitle:'添加收款合同',editTitle:'编辑收款合同',
  nameLabel:'合同 / 收款项目名称',uiName:'Receive',withCat:false,
  countId:'rcvCount',listId:'rcvList',endpoint:'/api/receivable',
  list:function(){return RECEIVABLES;}
});
var Cycle = { render:function(){ Reminder.render(); } };

/* ============ v1.36：收款处理窗口（实际收款日期 + 备注） ============ */
var Receipt = {
  _ruleId: null,
  _periodKey: null,
  _dueDate: '',
  _mode: 'dashboard',
  _pad: function(n){ return String(n).padStart(2,'0'); },
  _lastDay: function(y,m){ return new Date(y,m,0).getDate(); },
  // 该合同可选的收款期次：已有收款记录 + 提醒期次 + 近 12 个月/8 季度/5 年历史期次（供补录）
  periods: function(ruleId){
    var r=RECEIVABLES.find(function(x){return x.id===ruleId;});
    if(!r) return [];
    var list=[], seen={};
    function add(key,due,amount){
      if(!key || seen[key]) return;
      seen[key]=1;
      list.push({key:key,due_date:due||'',amount:Number(amount||0)});
    }
    RECEIPTS.filter(function(x){return x.rule_id===ruleId;}).forEach(function(x){
      add(x.period_key,x.due_date,x.amount);
    });
    (r.due_items||[]).forEach(function(it){ add(it.key,it.date,it.amount); });
    if(r.cycle_type!=='dates' && r.cycle_type!=='specific'){
      var now=new Date(), day=Number(r.day)||1, i, y, m, key, ds;
      if(r.cycle_type==='monthly'){
        for(i=0;i<12;i++){
          var d=new Date(now.getFullYear(),now.getMonth()-i,1);
          y=d.getFullYear(); m=d.getMonth()+1; key=y+'-'+m;
          ds=y+'-'+Receipt._pad(m)+'-'+Receipt._pad(Math.min(day,Receipt._lastDay(y,m)));
          add(key,ds,r.amount);
        }
      }else if(r.cycle_type==='quarterly'){
        for(i=0;i<8;i++){
          var dq=new Date(now.getFullYear(),now.getMonth()-i*3,1);
          y=dq.getFullYear(); m=dq.getMonth()+1; var q=Math.floor((m-1)/3)+1;
          key=y+'-Q'+q; var qm=(q-1)*3+1;
          ds=y+'-'+Receipt._pad(qm)+'-'+Receipt._pad(Math.min(day,Receipt._lastDay(y,qm)));
          add(key,ds,r.amount);
        }
      }else if(r.cycle_type==='yearly'){
        for(i=0;i<5;i++){
          y=now.getFullYear()-i; m=Number(r.month)||1; key=String(y);
          ds=y+'-'+Receipt._pad(m)+'-'+Receipt._pad(Math.min(day,Receipt._lastDay(y,m)));
          add(key,ds,r.amount);
        }
      }
    }
    list.sort(function(a,b){return (b.due_date||b.key).localeCompare(a.due_date||a.key);});
    return list;
  },
  fillRules: function(selected){
    var sel=document.getElementById('rpRule');
    sel.innerHTML=RECEIVABLES.map(function(r){
      return '<option value="'+r.id+'">'+esc(r.name)+'</option>';
    }).join('');
    if(selected) sel.value=String(selected);
  },
  fillPeriods: function(ruleId, preferred){
    var sel=document.getElementById('rpPeriod');
    var list=Receipt.periods(ruleId);
    sel.innerHTML=list.length?list.map(function(p){
      return '<option value="'+esc(p.key)+'">'+
        (p.due_date?esc(p.due_date):esc(p.key))+' 期'+(p.amount?' · '+money(p.amount):'')+'</option>';
    }).join(''):'<option value="">（该合同暂无可选期次）</option>';
    if(preferred){
      var hit=list.find(function(p){return p.key===preferred;});
      if(hit) sel.value=preferred;
    }
    Receipt.onPeriodChange();
  },
  onRuleChange: function(){
    var rid=Number(document.getElementById('rpRule').value)||0;
    Receipt.fillPeriods(rid);
  },
  onPeriodChange: function(){
    var rid, key;
    if(Receipt._mode==='dashboard'){
      rid=Receipt._ruleId; key=Receipt._periodKey;
    }else{
      rid=Number(document.getElementById('rpRule').value)||0;
      key=document.getElementById('rpPeriod').value;
    }
    var r=RECEIVABLES.find(function(x){return x.id===rid;});
    var p=(Receipt.periods(rid)||[]).find(function(x){return x.key===key;});
    var info=document.getElementById('rpDueInfo');
    if(!r || !p){ info.textContent='—'; return; }
    info.innerHTML=esc(r.name)+
      (p.due_date?' · 应收日期 '+esc(p.due_date):'')+
      (p.amount?' · 应收金额 '+money(p.amount):'')+
      (r.payer?' · 付款方 '+esc(r.payer):'');
  },
  // btn 为看板按钮且传入 periodKey → 固定某期；否则为收款页补录/编辑模式
  open: function(btn, ruleId, periodKey){
    var fixed=!!periodKey;
    Receipt._mode=fixed?'dashboard':'manage';
    Receipt._ruleId=Number(ruleId)||0;
    Receipt._periodKey=periodKey||'';
    var r=RECEIVABLES.find(function(x){return x.id===Receipt._ruleId;});
    if(!r){ toast('未找到收款合同',true); return; }
    document.getElementById('receiptModalTitle').textContent=fixed?'收款处理':'收款处理 / 补录';
    document.getElementById('rpSubmit').textContent='确认收款';
    document.getElementById('rpRuleWrap').style.display=fixed?'none':'';
    document.getElementById('rpPeriodWrap').style.display=fixed?'none':'';
    document.getElementById('rpHint').textContent=fixed
      ? '登记本期实际收款日期，保存后本期不再提醒。'
      : '可选择已收或历史期次，补录实际收款日期；已登记的期次可再次打开修改。';
    DateSeg.set(document.getElementById('rpDate'),todayStr());
    document.getElementById('rpNote').value='';
    DateSeg.mark(document.getElementById('rpDate'),false);
    if(fixed){
      var p=(Receipt.periods(Receipt._ruleId)||[]).find(function(x){return x.key===periodKey;})||{};
      Receipt._dueDate=p.due_date||'';
      Receipt.onPeriodChange();
    }else{
      Receipt.fillRules(Receipt._ruleId);
      Receipt.fillPeriods(Receipt._ruleId);
    }
    document.getElementById('receiptModal').classList.add('show');
  },
  edit: function(id){
    var rec=RECEIPTS.find(function(x){return x.id===id;});
    if(!rec){ toast('未找到收款记录',true); return; }
    Receipt._mode='manage';
    Receipt._ruleId=rec.rule_id;
    Receipt._periodKey=rec.period_key;
    document.getElementById('receiptModalTitle').textContent='修改收款记录';
    document.getElementById('rpSubmit').textContent='保存修改';
    document.getElementById('rpRuleWrap').style.display='';
    document.getElementById('rpPeriodWrap').style.display='';
    document.getElementById('rpHint').textContent='修改实际收款日期或备注，保存后同步更新记录。';
    Receipt.fillRules(rec.rule_id);
    Receipt.fillPeriods(rec.rule_id,rec.period_key);
    DateSeg.set(document.getElementById('rpDate'),rec.received_date||'');
    document.getElementById('rpNote').value=rec.note||'';
    DateSeg.mark(document.getElementById('rpDate'),false);
    document.getElementById('receiptModal').classList.add('show');
  },
  close: function(){
    document.getElementById('receiptModal').classList.remove('show');
  },
  save: function(){
    var ruleId, key, dueDate='';
    if(Receipt._mode==='dashboard'){
      ruleId=Receipt._ruleId; key=Receipt._periodKey; dueDate=Receipt._dueDate;
    }else{
      ruleId=Number(document.getElementById('rpRule').value)||0;
      key=document.getElementById('rpPeriod').value;
      var p=(Receipt.periods(ruleId)||[]).find(function(x){return x.key===key;});
      dueDate=p?(p.due_date||''):'';
    }
    if(!ruleId || !key){ toast('请选择收款合同和期次',true); return; }
    var dEl=document.getElementById('rpDate');
    var chk=DateSeg.check([{el:dEl,label:'实际收款日期',required:true}]);
    if(!chk.ok){ toast(chk.error,true); return; }
    var btn=document.getElementById('rpSubmit');
    btn.disabled=true;
    API.post('/api/receivable/receipt',{
      rule_id:ruleId, period_key:key, due_date:dueDate,
      received_date:chk.value, note:document.getElementById('rpNote').value.trim()
    }).then(function(res){
      btn.disabled=false;
      if(!res.ok){ toast(res.error||'保存失败，请重试',true); return; }
      toast('已记录收款');
      Receipt.close();
      App.reloadMeta().then(function(){
        Dashboard.refresh();
        if(App.page==='receivable') Receive.render();
      });
    }).catch(function(){ btn.disabled=false; toast('保存失败，请重试',true); });
  },
  render: function(){
    var cnt=document.getElementById('rcvReceiptCount');
    var box=document.getElementById('rcvReceiptList');
    if(!cnt || !box) return;
    cnt.textContent='('+RECEIPTS.length+')';
    box.innerHTML=RECEIPTS.length?RECEIPTS.map(function(x){
      return '<div class="todo-item"><div><div class="t1">'+
        esc(x.rule_name||('合同#'+x.rule_id))+
        ' <span class="badge green">已收 '+esc(x.received_date)+'</span></div>'+
        '<div class="t2">'+(x.due_date?'应收日期 '+esc(x.due_date):'期次 '+esc(x.period_key))+
        (x.amount?' · 应收 '+money(x.amount):'')+
        (x.note?' · 备注：'+esc(x.note):'')+'</div></div>'+
        '<div><button class="btn sm" onclick="Receipt.edit('+x.id+')">修改</button></div></div>';
    }).join(''):'<div class="muted small">暂无已收款记录。可在看板点「收款处理」，或在此补录历史已收期次。</div>';
  }
};

document.getElementById('rmCycle').onchange=Reminder.toggleCycle;
document.getElementById('rcCycle').onchange=Receive.toggleCycle;

/* ============ 启动 ============ */
/* ============ 资产管理（v1.16） ============ */
var Asset = {
  statusList: ['未申领','待发放','已发放','已报废'],
  rows: [],
  currentId: null,
  showDeleted: false,
  page: 1,
  pageSize: 20,
  pages: 1,
  fields: ['status','card_no','asset_no','name','spec','unit','price','purchase_date',
           'location','device_no','power_rated','power_running','note','scrap_date',
           'owner','rated_text','running_text'],
  ids: {
    status:'asStatus', card_no:'asCardNo', asset_no:'asAssetNo', name:'asName',
    spec:'asSpec', unit:'asUnit', price:'asPrice', purchase_date:'asPurchaseDate',
    location:'asLocation', device_no:'asDeviceNo', power_rated:'asPowerRated',
    power_running:'asPowerRunning', note:'asNote', scrap_date:'asScrapDate',
    owner:'asOwner', rated_text:'asRatedText', running_text:'asRunningText'
  },
  initSelects: function(){
    var opts=Asset.statusList.map(function(s){return '<option value="'+s+'">'+s+'</option>';}).join('');
    var f=document.getElementById('asFilterStatus');
    if(f){ var cur=f.value; f.innerHTML='<option value="">全部状态</option>'+opts; if(cur) f.value=cur; }
    var s=document.getElementById('asStatus');
    if(s){ var curv=s.value; s.innerHTML=opts; if(curv) s.value=curv; }
  },
  load: function(){
    Asset.initSelects();
    Asset.loadRule();
    var qs=[];
    var st=document.getElementById('asFilterStatus').value;
    var kw=document.getElementById('asFilterKw').value.trim();
    if(st) qs.push('status='+encodeURIComponent(st));
    if(kw) qs.push('keyword='+encodeURIComponent(kw));
    if(Asset.showDeleted) qs.push('deleted=1');
    API.get('/api/assets'+(qs.length?'?'+qs.join('&'):'')).then(function(res){
      Asset.rows=res.assets||[];
      Asset.page=1;
      Asset.render();
    });
  },
  resetFilter: function(){
    document.getElementById('asFilterStatus').value='';
    document.getElementById('asFilterKw').value='';
    document.getElementById('asShowDeleted').checked=false;
    Asset.showDeleted=false;
    Asset.load();
  },
  toggleDeleted: function(){
    Asset.showDeleted=document.getElementById('asShowDeleted').checked;
    Asset.load();
  },
  changePageSize: function(v){ Asset.pageSize=Number(v)||20; Asset.page=1; Asset.render(); },
  gotoPage: function(p){ Asset.page=p; Asset.render(); },
  render: function(){
    var body=document.getElementById('asBody');
    if(!body) return;
    var total=Asset.rows.length;
    Asset.pages=Math.max(1,Math.ceil(total/Asset.pageSize));
    if(Asset.page>Asset.pages) Asset.page=Asset.pages;
    if(Asset.page<1) Asset.page=1;
    var start=(Asset.page-1)*Asset.pageSize;
    var rows=Asset.rows.slice(start,start+Asset.pageSize);
    var cnt=document.getElementById('asCount');
    if(cnt) cnt.textContent='共 '+total+' 项'+(Asset.showDeleted?'（已删除）':'');
    var info=document.getElementById('asPageInfo');
    if(info) info.textContent='第 '+Asset.page+' / '+Asset.pages+' 页';
    if(!rows.length){
      body.innerHTML='<tr><td colspan="14" class="muted small">暂无资产，点「+ 新增资产」开始登记</td></tr>';
      Columns.apply('assets');
      return;
    }
    body.innerHTML=rows.map(function(a){
      var cls=a.status==='已发放'?'st-issued':(a.status==='已报废'?'st-scrapped':(a.status==='待发放'?'st-pending':'st-unclaimed'));
      var delBtn=(a.status==='未申领')?' <button class="btn danger sm" onclick="Asset.trash('+a.id+')">删除</button>':'';
      var acts=Asset.showDeleted
        ? '<button class="btn sm" onclick="Asset.restore('+a.id+')">恢复</button> <button class="btn danger sm" onclick="Asset.purge('+a.id+')">彻底删除</button>'
        : '<button class="btn sm" onclick="Asset.openForm('+a.id+')">编辑</button>'+delBtn;
      return '<tr'+(a.deleted_at?' class="row-deleted"':' ondblclick="Asset.rowDblClick(event,'+a.id+')"')+'>'+
        '<td><span class="asset-st '+cls+'">'+esc(a.status)+'</span></td>'+
        '<td><b>'+esc(a.card_no)+'</b></td><td>'+esc(a.asset_no)+'</td>'+
        '<td>'+esc(a.name)+'</td><td>'+esc(a.spec)+'</td><td>'+esc(a.unit)+'</td>'+
        '<td class="num">'+(Number(a.price)?money(a.price):'—')+'</td>'+
        '<td>'+esc(a.purchase_date)+'</td><td>'+esc(a.location)+'</td><td>'+esc(a.device_no)+'</td>'+
        '<td>'+esc(a.owner)+'</td><td>'+esc(a.scrap_date)+'</td>'+
        '<td class="asset-note">'+esc(a.note)+'</td><td class="act">'+acts+'</td></tr>';
    }).join('');
    Columns.apply('assets');
  },
  // v1.20：双击资产行打开编辑；已删除行不响应
  rowDblClick: function(ev,id){
    var tag=ev&&ev.target&&ev.target.tagName;
    if(tag==='INPUT'||tag==='BUTTON'||tag==='SELECT') return;
    var a=Asset.rows.find(function(x){return x.id===id;});
    if(a && a.deleted_at) return;
    Asset.openForm(id);
  },
  openForm: function(id){
    Asset.initSelects();
    Asset.currentId=id||null;
    OpHistory.load('asset', null);   // v1.30：先隐藏，避免上一条记录的历史残留
    document.getElementById('assetModalTitle').textContent=id?'编辑资产':'新增资产';
    document.getElementById('asDelete').style.display='none';
    var modal=document.getElementById('assetModal');
    modal.classList.add('show');
    modal.scrollTop=0;
    Asset.fields.forEach(function(k){ var el=document.getElementById(Asset.ids[k]); if(el) el.value=''; });
    document.getElementById('asStatus').value=Asset.statusList[0];
    DateSeg.syncAll();
    if(id){
      API.get('/api/asset?id='+id).then(function(res){
        var a=res.asset||{};
        Asset.fields.forEach(function(k){
          var el=document.getElementById(Asset.ids[k]);
          if(el) el.value=(a[k]==null?'':a[k]);
        });
        var del=document.getElementById('asDelete');
        if(del) del.style.display=(a.status==='未申领')?'':'none';
        DateSeg.syncAll();
        OpHistory.load('asset', id);   // v1.30：底部展示本条资产变更历史
      });
    }else{
      API.get('/api/asset/next-no').then(function(res){
        var c=document.getElementById('asCardNo');
        if(c && !c.value) c.value=res.card_no||'';
        var an=document.getElementById('asAssetNo');
        if(an && !an.value) an.value=res.asset_no||'';
      });
    }
    document.getElementById('asCardNo').focus();
  },
  closeForm: function(){
    document.getElementById('assetModal').classList.remove('show');
    Asset.currentId=null;
  },
  save: function(){
    var chk=DateSeg.check([
      {el:document.getElementById('asPurchaseDate'),label:'购置日期',required:false},
      {el:document.getElementById('asScrapDate'),label:'报废日期',required:false}
    ]);
    if(!chk.ok){ toast(chk.error,true); return; }
    var data={};
    Asset.fields.forEach(function(k){ var el=document.getElementById(Asset.ids[k]); data[k]=el?el.value:''; });
    if(!String(data.card_no).trim()){ toast('卡片编号不能为空',true); document.getElementById('asCardNo').focus(); return; }
    if(!String(data.asset_no).trim()){ toast('资产编号不能为空',true); document.getElementById('asAssetNo').focus(); return; }
    if(Asset.currentId) data.id=Asset.currentId;
    API.post('/api/asset',data).then(function(res){
      if(res && res.error){ toast('保存失败：'+res.error,true); return; }
      toast('已保存资产 '+(data.card_no||''));
      Asset.closeForm();
      Asset.load();
    });
  },
  trash: function(id){
    if(!confirm('确定删除这项资产？删除后可在「显示已删除」中恢复。')) return;
    API.del('/api/asset?id='+id).then(function(res){
      if(!res.ok){ toast(res.msg||'删除失败',true); return; }
      toast('已移入回收站'); Asset.load();
    });
  },
  restore: function(id){
    API.post('/api/asset/restore',{id:id}).then(function(res){
      if(!res.ok){ toast(res.msg||'恢复失败',true); return; }
      toast('已恢复'); Asset.load();
    });
  },
  purge: function(id){
    if(!confirm('彻底删除后不可恢复，确定继续？')) return;
    API.post('/api/asset/purge',{id:id}).then(function(res){
      if(!res.ok){ toast(res.msg||'删除失败',true); return; }
      toast('已彻底删除'); Asset.load();
    });
  },
  deleteCurrent: function(){
    if(!Asset.currentId) return;
    Asset.trash(Asset.currentId);
    Asset.closeForm();
  },
  rule: null,
  loadRule: function(){
    API.get('/api/asset/rule').then(function(rule){
      Asset.rule=rule||null;
      Asset.paintRule();
    }).catch(function(){});
  },
  paintRule: function(){
    var r=Asset.rule; if(!r) return;
    var el=document.getElementById('asRuleText');
    if(el) el.textContent=(r.prefix||'BY')+' + '+(r.digits||4)+' 位序号（从 '+(r.start_no||1)+' 起）';
    var el2=document.getElementById('asRuleText2');
    if(el2) el2.textContent=(r.asset_prefix||'BY')+' + 年份 + 4 位序号';
    var set=function(id,v){ var e=document.getElementById(id); if(e) e.textContent=v; };
    set('setRulePrefix',r.prefix); set('setRuleDigits',r.digits);
    set('setRuleStart',r.start_no); set('setRuleNext',r.next_no);
    set('setRuleAssetPrefix',r.asset_prefix||'BY'); set('setRuleYear',r.asset_year||new Date().getFullYear());
    set('setRuleAssetStart',r.asset_start_no||1); set('setRuleNextAsset',r.next_asset_no||'—');
    var p=document.getElementById('ruleNextPreview');
    if(p) p.textContent='下一个卡片编号：'+(r.next_no||'—');
    var p2=document.getElementById('ruleNextAssetPreview');
    if(p2) p2.textContent='下一个资产编号：'+(r.next_asset_no||'—');
  },
  openRule: function(){
    if(!Asset.rule) Asset.loadRule();
    var r=Asset.rule||{prefix:'BY',start_no:1,next_no:'BY0001',asset_prefix:'BY',asset_start_no:1,next_asset_no:'BY20260001'};
    var pre=document.getElementById('rulePrefix'); if(pre) pre.value=r.prefix||'BY';
    var st=document.getElementById('ruleStartNo'); if(st) st.value=r.start_no||1;
    var apre=document.getElementById('ruleAssetPrefix'); if(apre) apre.value=r.asset_prefix||'BY';
    var ast=document.getElementById('ruleAssetStartNo'); if(ast) ast.value=r.asset_start_no||1;
    var p=document.getElementById('ruleNextPreview');
    if(p) p.textContent='下一个卡片编号：'+(r.next_no||'—');
    var p2=document.getElementById('ruleNextAssetPreview');
    if(p2) p2.textContent='下一个资产编号：'+(r.next_asset_no||'—');
    var modal=document.getElementById('assetRuleModal');
    modal.classList.add('show'); modal.scrollTop=0;
    if(pre) pre.focus();
  },
  closeRule: function(){
    document.getElementById('assetRuleModal').classList.remove('show');
  },
  saveRule: function(){
    var preEl=document.getElementById('rulePrefix'), stEl=document.getElementById('ruleStartNo');
    var apreEl=document.getElementById('ruleAssetPrefix'), astEl=document.getElementById('ruleAssetStartNo');
    var pre=(preEl.value||'').trim(), st=(stEl.value||'').trim();
    var apre=(apreEl?apreEl.value:'').trim(), ast=(astEl?astEl.value:'').trim();
    if(!pre){ toast('卡片编号前缀不能为空',true); preEl.focus(); return; }
    if(!/^\d+$/.test(st) || Number(st)<1 || Number(st)>999999){
      toast('卡片编号开始序号须为 1～999999 的整数',true); stEl.focus(); return;
    }
    if(!apre){ toast('资产编号前缀不能为空',true); apreEl.focus(); return; }
    if(!/^\d+$/.test(ast) || Number(ast)<1 || Number(ast)>999999){
      toast('资产编号开始序号须为 1～999999 的整数',true); astEl.focus(); return;
    }
    API.post('/api/asset/rule',{prefix:pre,start_no:Number(st),asset_prefix:apre,asset_start_no:Number(ast)}).then(function(res){
      if(!res || !res.ok){ toast('保存失败：'+((res&&res.error)||'未知错误'),true); return; }
      Asset.rule=res.rule||null;
      Asset.paintRule();
      toast('编码规则已保存，卡片编号：'+(Asset.rule?Asset.rule.next_no:'')+' / 资产编号：'+(Asset.rule?Asset.rule.next_asset_no:''));
      Asset.closeRule();
    });
  }
};

/* ============ v1.28 操作日志 ============ */
var OpLog = {
  MODULES: ['费用记录','资产','周期付款','收款','常用摘要词','命名列表','变更清单','资产编码规则','系统设置'],
  ACTIONS: ['新增','修改','状态变更','删除（回收站）','删除','批量删除','重命名','恢复','彻底删除','自动生成','自动清除','批量导入','数据初始化'],
  inited: false,
  init: function(){
    if(OpLog.inited) return;
    OpLog.inited=true;
    var m=document.getElementById('opModule'), a=document.getElementById('opAction');
    if(m){ OpLog.MODULES.forEach(function(x){ var o=document.createElement('option'); o.value=x; o.textContent=x; m.appendChild(o); }); }
    if(a){ OpLog.ACTIONS.forEach(function(x){ var o=document.createElement('option'); o.value=x; o.textContent=x; a.appendChild(o); }); }
  },
  resetFilter: function(){
    ['opModule','opAction','opFrom','opTo','opKeyword'].forEach(function(id){
      var el=document.getElementById(id); if(el) el.value='';
    });
    OpLog.load();
  },
  qs: function(){
    var g=function(id){ var e=document.getElementById(id); return e?String(e.value||'').trim():''; };
    var p=[];
    if(g('opModule')) p.push('module='+encodeURIComponent(g('opModule')));
    if(g('opAction')) p.push('action='+encodeURIComponent(g('opAction')));
    if(g('opFrom')) p.push('date_from='+encodeURIComponent(g('opFrom')));
    if(g('opTo')) p.push('date_to='+encodeURIComponent(g('opTo')));
    if(g('opKeyword')) p.push('keyword='+encodeURIComponent(g('opKeyword')));
    return p.length?('?'+p.join('&')):'';
  },
  load: function(){
    OpLog.init();
    var box=document.getElementById('opLogList');
    if(!box) return;
    box.innerHTML='<div class="op-empty">加载中…</div>';
    API.get('/api/op-logs'+OpLog.qs()).then(function(res){
      var logs=(res&&res.logs)||[];
      document.getElementById('opLogCount').textContent='共 '+logs.length+' 条'+(logs.length>=500?'（最多显示最近 500 条）':'');
      if(!logs.length){ box.innerHTML='<div class="op-empty">没有符合条件的日志记录</div>'; return; }
      // 按 op_id 分组：同一操作的多字段改动合并展示
      var groups=[], map={};
      logs.forEach(function(r){
        var k=r.op_id||('row'+r.id);
        if(!map[k]){ map[k]={ts:r.ts,module:r.module,action:r.action,target:r.target,changes:[],details:[]}; groups.push(map[k]); }
        if(r.field) map[k].changes.push(r);
        else if(r.detail) map[k].details.push(r.detail);
      });
      var actCls=function(a){
        if(a.indexOf('删除')>=0||a.indexOf('清除')>=0||a.indexOf('彻底')>=0) return 'op-act del';
        if(a==='新增'||a==='批量导入') return 'op-act add';
        return 'op-act';
      };
      box.innerHTML=groups.map(function(gp){
        var ch=gp.changes.map(function(c){
          return '<div class="op-change"><span class="op-field">'+esc(c.field)+'</span>'+
            '<span class="op-old">'+esc(c.old_value)+'</span>'+
            '<span class="op-arrow">→</span>'+
            '<span class="op-new">'+esc(c.new_value)+'</span></div>';
        }).join('');
        var dt=gp.details.map(function(d){ return '<div class="op-detail">'+esc(d)+'</div>'; }).join('');
        return '<div class="op-item"><div class="op-head">'+
          '<span class="op-time">'+esc(gp.ts)+'</span>'+
          '<span class="op-mod">'+esc(gp.module)+'</span>'+
          '<span class="'+actCls(gp.action)+'">'+esc(gp.action)+'</span>'+
          '<span class="op-target">'+esc(gp.target)+'</span></div>'+
          (ch?'<div class="op-changes">'+ch+'</div>':'')+dt+'</div>';
      }).join('');
    }).catch(function(e){ box.innerHTML='<div class="op-empty">加载失败：'+esc(e.message)+'</div>'; });
  },
  clearAll: function(){
    if(!confirm('确定清空全部操作日志吗？此操作不可恢复。\n建议先确认不需要追溯历史改动。')) return;
    API.del('/api/op-logs').then(function(res){
      if(res&&res.ok){ toast('操作日志已清空'); OpLog.load(); }
      else toast('清空失败',true);
    });
  }
};

// v1.31：在每条记录的编辑弹窗底部展示该记录自身的变更历史，默认折叠；单击/双击均可展开
var OpHistory = {
  MODULE: {rec:'费用记录', asset:'资产', rem:'周期付款', rcv:'收款'},
  _t: {},
  // 单击：延迟执行，给双击留出取消窗口，避免双击时两次 toggle 抵消
  toggle: function(key){
    var self=this;
    this._t=this._t||{};
    if(this._t[key]) clearTimeout(this._t[key]);
    this._t[key]=setTimeout(function(){
      delete self._t[key];
      self._apply(key);
    }, 200);
  },
  // 双击：取消待执行的单击，只切换一次
  dbl: function(key){
    var self=this;
    this._t=this._t||{};
    if(this._t[key]){ clearTimeout(this._t[key]); delete self._t[key]; }
    this._apply(key);
  },
  _apply: function(id){
    // 传入的是完整元素 id（如 hist-rec），不要再拼 'hist-' 前缀
    var el=document.getElementById(id);
    if(el) el.classList.toggle('collapsed');
  },
  load: function(key, id){
    var box=document.getElementById('hist-'+key);
    if(!box) return;
    box.classList.add('collapsed');   // 每次打开弹窗默认折叠
    var body=document.getElementById('hist-'+key+'-body');
    var cnt=document.getElementById('hist-'+key+'-count');
    if(!id){
      box.style.display='none';
      if(body) body.innerHTML='';
      if(cnt) cnt.textContent='';
      return;
    }
    box.style.display='';
    body.innerHTML='<div class="op-empty">加载中…</div>';
    var module=OpHistory.MODULE[key]||key;
    API.get('/api/op-logs?module='+encodeURIComponent(module)+'&target_id='+encodeURIComponent(id)+'&limit=200')
      .then(function(res){
        var logs=(res&&res.logs)||[];
        if(cnt) cnt.textContent='共 '+logs.length+' 条'+(logs.length>=200?'（仅显示最近 200 条）':'');
        if(!logs.length){
          body.innerHTML='<div class="op-empty">暂无变更记录（v1.29 起记录）</div>';
          return;
        }
        // 同一操作的多字段改动合并展示，与「操作日志」页一致
        var groups=[], map={};
        logs.forEach(function(r){
          var k=r.op_id||('row'+r.id);
          if(!map[k]){ map[k]={ts:r.ts,action:r.action,target:r.target,changes:[],details:[]}; groups.push(map[k]); }
          if(r.field) map[k].changes.push(r);
          else if(r.detail) map[k].details.push(r.detail);
        });
        var actCls=function(a){
          if(a.indexOf('删除')>=0||a.indexOf('清除')>=0||a.indexOf('彻底')>=0) return 'op-act del';
          if(a==='新增'||a==='批量导入') return 'op-act add';
          return 'op-act';
        };
        body.innerHTML=groups.map(function(gp){
          var ch=gp.changes.map(function(c){
            return '<div class="op-change"><span class="op-field">'+esc(c.field)+'</span>'+
              '<span class="op-old">'+esc(c.old_value)+'</span>'+
              '<span class="op-arrow">→</span>'+
              '<span class="op-new">'+esc(c.new_value)+'</span></div>';
          }).join('');
          var dt=gp.details.map(function(d){ return '<div class="op-detail">'+esc(d)+'</div>'; }).join('');
          return '<div class="op-item"><div class="op-head">'+
            '<span class="op-time">'+esc(gp.ts)+'</span>'+
            '<span class="'+actCls(gp.action)+'">'+esc(gp.action)+'</span>'+
            '<span class="op-target">'+esc(gp.target)+'</span></div>'+
            (ch?'<div class="op-changes">'+ch+'</div>':'')+dt+'</div>';
        }).join('');
        body.scrollTop=0;
      }).catch(function(e){
        body.innerHTML='<div class="op-empty">加载失败：'+esc(e&&e.message?e.message:e)+'</div>';
      });
  }
};

/* ============ v1.37：日历提醒模块 ============ */
var Cal = {
  year: new Date().getFullYear(),
  month: new Date().getMonth()+1,
  selected: todayStr(),
  _editId: null,
  _popupQueue: [],
  _popupItem: null,
  _pad: function(n){ return String(n).padStart(2,'0'); },
  ds: function(y,m,d){ return y+'-'+Cal._pad(m)+'-'+Cal._pad(d); },
  badge: function(){
    var n=(CAL_REMINDERS||[]).filter(function(it){return !it.done_at;}).length;
    var b=document.getElementById('calBadge'); if(!b) return;
    b.textContent=n>0?String(n):'';
    b.classList.toggle('show',n>0);
  },
  shiftMonth: function(delta){
    var d=new Date(Cal.year,Cal.month-1+delta,1);
    Cal.year=d.getFullYear(); Cal.month=d.getMonth()+1;
    Cal.render();
  },
  today: function(){
    var d=new Date();
    Cal.year=d.getFullYear(); Cal.month=d.getMonth()+1; Cal.selected=todayStr();
    Cal.render();
  },
  render: function(){
    var y=Cal.year,m=Cal.month;
    var hint=document.getElementById('calHint');
    if(hint) hint.textContent=y+' 年 '+m+' 月 · 点击日期查看/设置提醒';
    var first=new Date(y,m-1,1), start=first.getDay();
    var days=new Date(y,m,0).getDate(), prevDays=new Date(y,m-1,0).getDate();
    var cells=[];
    for(var i=0;i<42;i++){
      var day=i-start+1, cy=y, cm=m, cd=day, out=false;
      if(day<1){ cm=m-1; cd=prevDays+day; if(cm<1){cm=12;cy=y-1;} out=true; }
      else if(day>days){ cm=m+1; cd=day-days; if(cm>12){cm=1;cy=y+1;} out=true; }
      var ds=Cal.ds(cy,cm,cd);
      var list=(CAL_AGENDA||{})[ds]||[];
      var custom=list.filter(function(x){return x.source==='custom';});
      var seen={}, dots='';
      list.forEach(function(x){
        if(seen[x.source]) return;
        seen[x.source]=1;
        var done=list.filter(function(z){return z.source===x.source;}).every(function(z){return z.done;});
        dots+='<i class="dot '+esc(x.source)+(done?' done':'')+'" title="'+esc(x.sourceLabel)+'"></i>';
      });
      var txt='';
      if(custom.length){
        txt='<div class="cal-cell-txt'+(custom[0].done?' done':'')+'">'+esc(custom[0].title)+'</div>';
        if(custom.length>1) txt+='<div class="cal-cell-more">共 '+custom.length+' 条提醒</div>';
      }else if(list.length){
        txt='<div class="cal-cell-txt">'+esc(list[0].sourceLabel)+' · '+esc(list[0].title)+'</div>';
        if(list.length>1) txt+='<div class="cal-cell-more">另有 '+(list.length-1)+' 项</div>';
      }
      cells.push('<div class="cal-cell'+(out?' out':'')+(ds===todayStr()?' today':'')+(ds===Cal.selected?' sel':'')+
        '" onclick="Cal.openDay(\''+ds+'\')"><div class="cal-dayno">'+cd+'</div>'+
        (dots?'<div class="cal-dots">'+dots+'</div>':'')+txt+'</div>');
    }
    var grid=document.getElementById('calGrid');
    if(grid) grid.innerHTML='<div class="cal-week">'+['日','一','二','三','四','五','六'].map(
      function(w){return '<div>周'+w+'</div>';}).join('')+'</div><div class="cal-grid">'+cells.join('')+'</div>';
    Cal.renderDayList();
    Cal.renderAllList();
  },
  dayItemsHtml: function(ds){
    var list=(CAL_AGENDA||{})[ds]||[];
    if(!list.length) return '<div class="muted small" style="padding:8px 2px">这一天暂无提醒，点下方「+ 设置提醒」即可添加。</div>';
    return list.map(function(x){
      if(x.source==='custom'){
        return '<div class="cal-item'+(x.done?' done':'')+'"><div><div class="t1">'+esc(x.title)+
          ' <span class="badge'+(x.done?'':' amber')+'">'+(x.done?'已处理':esc(x.time||'按天提醒'))+'</span></div>'+
          '<div class="t2">日历提醒'+(x.note?' · 备注：'+esc(x.note):'')+'</div></div>'+
          '<div class="cal-item-btns">'+
          (x.done?'':'<button class="btn sm" onclick="Cal.handle('+x.id+')">处理</button>')+
          '<button class="btn sm" onclick="Cal.edit('+x.id+')">编辑</button>'+
          '<button class="btn sm danger" onclick="Cal.del('+x.id+')">删除</button></div></div>';
      }
      return '<div class="cal-item'+(x.done?' done':'')+'"><div><div class="t1">'+esc(x.title)+
        ' <span class="tag">'+esc(x.sourceLabel)+'</span>'+(x.done?' <span class="tag">已处理</span>':'')+'</div>'+
        '<div class="t2">'+esc(x.date)+(x.amount?' · '+money(x.amount):'')+
        (x.note?' · '+esc(x.note):'')+'</div></div>'+
        '<div class="cal-item-btns"><button class="btn sm" onclick="Cal.gotoPage(\''+esc(x.page)+'\')">查看</button></div></div>';
    }).join('');
  },
  renderDayList: function(){
    var t=document.getElementById('calDayTitle');
    if(t) t.textContent=Cal.selected+' 当天提醒';
    var box=document.getElementById('calDayList');
    if(box) box.innerHTML=Cal.dayItemsHtml(Cal.selected);
  },
  renderAllList: function(){
    var cnt=document.getElementById('calAllCount');
    var list=CAL_REMINDERS||[];
    if(cnt) cnt.textContent=list.filter(function(x){return !x.done_at;}).length+' 条待处理 / 共 '+list.length+' 条';
    var box=document.getElementById('calAllList');
    if(!box) return;
    box.innerHTML=list.length?list.map(function(x){
      return '<div class="cal-item'+(x.done_at?' done':'')+'"><div><div class="t1">'+esc(x.title)+
        ' <span class="badge'+(x.done_at?'':' amber')+'">'+(x.done_at?'已处理':esc(x.remind_time||'按天提醒'))+'</span></div>'+
        '<div class="t2">'+esc(x.remind_date)+(x.note?' · 备注：'+esc(x.note):'')+'</div></div>'+
        '<div class="cal-item-btns">'+
        (x.done_at?'':'<button class="btn sm" onclick="Cal.handle('+x.id+')">处理</button>')+
        '<button class="btn sm" onclick="Cal.edit('+x.id+')">编辑</button>'+
        '<button class="btn sm danger" onclick="Cal.del('+x.id+')">删除</button></div></div>';
    }).join(''):'<div class="muted small">暂无自定义提醒，点击上方日期或「+ 新建提醒」添加。</div>';
  },
  gotoPage: function(page){ Cal.closeDay(); App.go(page); },
  openDay: function(ds){
    Cal.selected=ds;
    Cal.render();
    var t=document.getElementById('calDayTitleModal');
    if(t) t.textContent=ds+' 的提醒';
    var box=document.getElementById('calDayModalList');
    if(box) box.innerHTML=Cal.dayItemsHtml(ds);
    document.getElementById('calDayModal').classList.add('show');
  },
  closeDay: function(){ document.getElementById('calDayModal').classList.remove('show'); },
  openForm: function(id, ds){
    Cal._editId=id||null;
    var title=document.getElementById('calTitle');
    var date=document.getElementById('calDate');
    var time=document.getElementById('calTime');
    var note=document.getElementById('calNote');
    var old=id?(CAL_REMINDERS||[]).find(function(x){return x.id===id;}):null;
    document.getElementById('calFormTitle').textContent=old?'编辑提醒':'设置提醒';
    title.value=old?old.title:'';
    DateSeg.set(date, old?old.remind_date:(ds||Cal.selected||todayStr()));
    time.value=old?(old.remind_time||''):'09:00';
    note.value=old?(old.note||''):'';
    document.getElementById('calFormModal').classList.add('show');
    setTimeout(function(){ title.focus(); },40);
  },
  closeForm: function(){ document.getElementById('calFormModal').classList.remove('show'); Cal._editId=null; },
  edit: function(id){ Cal.openForm(id); },
  save: function(){
    DateSeg.flushAll();
    var title=document.getElementById('calTitle').value.trim();
    if(!title){ toast('请填写提醒内容',true); return; }
    var d=DateSeg.read(document.getElementById('calDate'));
    var mt=d.match(/^(\d{4})-(\d{2})-(\d{2})$/);
    var valid=mt && new Date(Number(mt[1]),Number(mt[2])-1,Number(mt[3])).getTime() &&
      new Date(Number(mt[1]),Number(mt[2])-1,Number(mt[3])).getDate()===Number(mt[3]);
    if(!valid){ toast('提醒日期不是有效日期，未保存',true); return; }
    var t=document.getElementById('calTime').value.trim();
    if(t && !/^([01]\d|2[0-3]):[0-5]\d$/.test(t)){ toast('提醒时间格式应为 HH:MM',true); return; }
    var note=document.getElementById('calNote').value.trim();
    API.post('/api/calendar/reminder',{id:Cal._editId,title:title,remind_date:d,remind_time:t,note:note}).then(function(res){
      if(!res.ok){ toast(res.error||'保存失败',true); return; }
      toast(Cal._editId?'提醒已更新':'提醒已设置');
      Cal.closeForm(); Cal.closeDay();
      App.reloadMeta().then(function(){ Dashboard.refresh(); });
    });
  },
  handle: function(id){
    API.post('/api/calendar/reminder/handle',{id:id}).then(function(res){
      if(!res.ok){ toast('处理失败，请重试',true); return; }
      toast('已处理，不再提醒');
      App.reloadMeta().then(function(){ Dashboard.refresh(); });
    });
  },
  del: function(id){
    if(!confirm('确定删除这条日历提醒吗？')) return;
    API.post('/api/calendar/reminder/delete',{id:id}).then(function(res){
      if(!res.ok){ toast('删除失败，请重试',true); return; }
      toast('已删除提醒');
      App.reloadMeta().then(function(){ Dashboard.refresh(); });
    });
  },
  // 后端到点触发推送 / 前端启动补弹
  onServerPopup: function(items){
    (items||[]).forEach(function(it){ Cal._popupQueue.push(it); });
    Cal.showNextPopup();
  },
  checkPopups: function(){
    API.get('/api/calendar/popups').then(function(res){
      Cal.onServerPopup(res.items||[]);
    }).catch(function(){});
  },
  showNextPopup: function(){
    if(Cal._popupItem || !Cal._popupQueue.length) return;
    var it=Cal._popupQueue.shift();
    Cal._popupItem=it;
    document.getElementById('cpTitle').textContent=it.title||'';
    document.getElementById('cpMeta').textContent=(it.remind_date||'')+' '+(it.remind_time||'按天提醒')+
      (it.overdue?' · 已逾期':'');
    var nw=document.getElementById('cpNoteWrap');
    if(it.note){ nw.style.display='block'; nw.textContent='备注：'+it.note; }
    else nw.style.display='none';
    document.getElementById('calPopupModal').classList.add('show');
  },
  dismissPopup: function(){
    var it=Cal._popupItem;
    Cal._popupItem=null;
    document.getElementById('calPopupModal').classList.remove('show');
    if(it) API.post('/api/calendar/popup-shown',{id:it.id}).catch(function(){});
    Cal.showNextPopup();
  },
  handlePopup: function(){
    var it=Cal._popupItem;
    Cal._popupItem=null;
    document.getElementById('calPopupModal').classList.remove('show');
    if(it) API.post('/api/calendar/reminder/handle',{id:it.id}).then(function(){
      App.reloadMeta().then(function(){ Dashboard.refresh(); });
    });
    Cal.showNextPopup();
  }
};

DateSeg.enhanceAll();
App.init();
