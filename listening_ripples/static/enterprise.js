import {confirmAction,enhanceControls} from './controls.js'
import {icon} from './graphics.js'

// Mounted as one optional tab inside the existing dashboard. The outer shell owns auth and navigation.
export function mountTeam(host, initial={}, remember=()=>{}) {
const root=host.attachShadow({mode:'open'})
root.innerHTML=`<link rel="stylesheet" href="/enterprise.css">
  <div class="teamHead"><div id="project"></div><footer id="account"></footer></div>
  <nav aria-label="项目功能"></nav>
  <main><header><div><small id="scope"></small><h1>团队协作</h1></div><div id="tools"></div></header>
    <section id="content" aria-live="polite">正在加载…</section></main>
  <dialog class="modalFrame" aria-labelledby="title"></dialog><div id="message" role="status" hidden></div>`
const $=q=>root.querySelector(q), box=$('dialog'), main=$('#content')
const esc=x=>String(x??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]))
const roles={admin:'企业管理员',lead:'项目主管',agent:'值班员',analyst:'分析师',viewer:'只读成员',auditor:'审计员'}
const providers={feishu:'飞书',dingtalk:'钉钉',wecom:'企业微信',telegram:'Telegram',email:'邮件',ntfy:'ntfy',bark:'Bark',slack:'Slack'}
const sources={zhihu:'知乎',douyin:'抖音',weibo:'微博',xiaohongshu:'小红书'}
const modes={urgent:'即时通知',backup:'备用通知',digest:'定时摘要'}
const kinds={daily:'项目日报',sync:'个人任务同步',expiry:'授权到期',collect:'采集',analysis:'分析',notify:'即时预警',digest:'定时摘要',test:'测试',sla:'超时检查',window:'趋势采样'}
const labels={open:'待认领',working:'处理中',review:'待复核',closed:'已关闭',queued:'排队中',running:'执行中',failed:'失败',sent:'渠道已受理',unknown:'结果未知',skipped:'无符合项',partial:'部分完成',done:'完成',held:'已隔离'}
const errors={comments_not_approved:'需要批准评论用途才能导入评论',comment_limit:'本月评论额度已用完',independent_review:'请由另一位具备权限的成员复核',invalid_settings:'请检查必填内容和输入格式',mfa_required:'请先绑定动态验证码并重新登录',invalid_code:'动态验证码错误或已过期',forbidden:'没有执行此操作的权限',invalid_target:'请选择有效值班员或主管',version_conflict:'预警已更新，请刷新后重试',config_key_missing:'服务端尚未配置 WAVES_CONFIG_KEY',source_not_approved:'来源未获批准、已过期或采集频率不符',test_required:'请先测试，并在通知记录中确认渠道已受理',invitation_invalid:'邀请码无效、邮箱不符或已过期',existing_account:'已有账号，请登录后在项目菜单中加入',item_limit:'本月内容额度已用完',approval_required:'需先完成审批',not_found:'记录不存在或权限已撤销',project_paused:'项目已暂停',test_cooldown:'请在一分钟后再试',invalid_destination:'请检查渠道凭证格式',invalid_state:'状态已经变化，请刷新',busy:'正在投递，请稍后重试'}
const pages={
  home:['⌂','工作台','admin lead agent analyst viewer'],watch:['◷','监控任务','admin lead agent analyst'],
  items:['≡','原文与研判','lead agent analyst'],alerts:['△','预警中心','admin lead agent analyst'],
  reports:['▤','报告与导出','admin lead analyst'],jobs:['↗','通知与任务记录','admin lead auditor'],
  channels:['✉','通知渠道','admin lead auditor'],permits:['◎','来源授权','admin lead auditor'],
  members:['♙','项目成员','admin lead agent analyst'],usage:['◴','合约与用量','admin lead auditor'],audit:['⌕','审计日志','admin lead auditor']}
let directory,project,tab=initial.tab||'home',seq=0,timeout,cache={},filter='',cursor='',offset=0,criteria={}
const role=(...keys)=>keys.includes(project?.role)
const token=()=>sessionStorage.getItem('waves.auth')
const pid=()=>project?.id
const key=()=>crypto.randomUUID()
const at=s=>s?new Date(s*1000).toLocaleString('zh-CN',{timeZone:project?.timezone||'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}):'—'
const button=(op,label,id='',cls='')=>`<button type="button" data-op="${op}" data-id="${esc(id)}" class="${cls}">${esc(label)}</button>`
const primary=(op,label,id)=>button(op,label,id,'primary')
const tag=(name,bad=false)=>`<span class="pill ${bad?'red':''}">${esc(name)}</span>`
const input=(name,label,value='',attrs='')=>`<label>${label}<input name="${name}" value="${esc(value)}" ${attrs}></label>`
const check=(name,label,v=false)=>`<label><input type="checkbox" name="${name}" ${v?'checked':''}> ${label}</label>`
const select=(name,label,choices,v='',filterLabel='')=>{
  const entries=Object.entries(choices)
  // Keep the reset option first even when levels have numeric keys.
  if(filterLabel) entries.unshift(['',filterLabel])
  const options=entries.map(([id,s])=>
    `<option value="${esc(id)}" ${String(v)===id?'selected':''}>${esc(s)}</option>`).join('')
  const attrs=filterLabel ? `data-filter="${name}" aria-label="${filterLabel}"`
    : name==='project' ? 'aria-label="切换项目"' : ''
  const field=`<select name="${name}" ${attrs}>${options}</select>`
  return label?`<label>${label}${field}</label>`:field
}
const empty=(s,action='')=>`<article class="empty"><img src="/wave.svg" alt=""><h2>${s}</h2>${action}</article>`
const table=(heads,rows)=>rows.length?`<div class="scroll"><table><thead><tr>${heads.map(h=>'<th>'+h+'</th>').join('')}</tr></thead><tbody>${rows.map(row=>'<tr>'+row.map((v,i)=>'<td data-field="'+esc(heads[i])+'">'+v+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`:empty('暂无符合条件的记录')
const panel=(title,s)=>`<article class="panel"><h2>${esc(title)}</h2>${s}</article>`
const json=x=>`<pre>${esc(JSON.stringify(x,null,2))}</pre>`
const split=s=>s.split(/[,，]/).map(x=>x.trim()).filter(Boolean)
function flash(s){
  if(box.open){box.querySelector('[role=status]').textContent=s;return}
  $('#message').textContent=s;$('#message').hidden=false;clearTimeout(timeout)
  timeout=setTimeout(()=>$('#message').hidden=true,5000)
}
function fail(e){flash(errors[e.message]||e.message||'操作失败')}
function login(){
  sessionStorage.removeItem('waves.auth')
  location.reload()
}
async function request(path,body,method=body===undefined?'GET':'POST',headers={},blob=false){
  const url='/api/v2'+(path.startsWith('!')?path.slice(1):'/projects/'+pid()+path)
  const res=await fetch(url,{method,cache:'no-store',headers:{'Content-Type':'application/json',...(token()?{Authorization:'Bearer '+token()}:{}),...headers},body:JSON.stringify(body)})
  if(res.status===401){login();throw Error('请重新登录')}
  if(!res.ok){const err=await res.json().catch(()=>({}));throw Error(typeof err.detail==='string'?err.detail:'操作失败，请核对输入')}
  return blob?res.blob():res.json()
}
function modal(title,html,save,label='保存'){
  box.innerHTML=`<header class="modalHead"><h2 id="title">${esc(title)}</h2>${button('close','关闭')}</header>
    <form class="modalBody">${html}<p role="status" class="red"></p>${save?`<button class="primary">${label}</button>`:''}</form>`
  enhanceControls(box)
  if(!box.open){
    box.showModal()
    // Page selectors cannot see an open dialog inside this shadow root.
    host.setAttribute('data-modal-open','')
  }
  const f=box.querySelector('form')
  f.onsubmit=async e=>{
    e.preventDefault()
    if(!save)return
    const submit=f.querySelector('button:not([type=button])')
    submit.disabled=true
    try{
      const data=Object.fromEntries(new FormData(f))
      for(const el of f.elements){
        if(el.type==='number')data[el.name]=Number(el.value)
        if(el.type==='checkbox')data[el.name]=el.checked
      }
      const stay=await save(data)
      if(!stay&&box.querySelector('form')===f){box.close();await render();flash('已保存')}
    }catch(e){fail(e)}finally{submit.disabled=false}
  }
}
box.addEventListener('close',()=>{
  if(box.open)return
  host.removeAttribute('data-modal-open')
  box.replaceChildren()
})
async function start(prefer){
  if(!token())return login()
  directory=await request('!/projects')
  const hash=prefer||initial.project, aid=initial.case
  initial={}
  project=directory.projects.find(x=>x.id===(prefer||hash))||directory.projects[0]
  $('#account').innerHTML=button('new','新建或加入项目')+(!directory.mfa?button('mfa','绑定动态验证码'):'')+button('logout','退出所有会话')
  if(!project){
    $('nav').replaceChildren();$('#project').replaceChildren();$('#tools').replaceChildren();$('#scope').textContent=''
    main.innerHTML=empty('还没有加入企业项目',primary('new','新建或加入项目'))
    return
  }
  if(hash===project.id&&aid&&/^[a-f0-9]{32}$/.test(aid))tab='alerts'
  if(host.isConnected)history.replaceState(null,'','#team/'+pid())
  $('#project').innerHTML=select('project','',Object.fromEntries(directory.projects.map(x=>[x.id,x.company+' · '+x.name])),pid())+`<small>${roles[project.role]} · ${project.active?'使用中':'已暂停'}</small>`
  enhanceControls($('#project'))
  if(!pages[tab]?.[2].split(' ').includes(project.role)||!project.active)tab=role('auditor')?'audit':!project.active&&role('admin','lead')?'usage':'home'
  await render()
  if(hash===pid()&&aid&&tab==='alerts'&&/^[a-f0-9]{32}$/.test(aid))await openCase(aid)

}
function newProject(){
  modal('项目管理',select('mode','操作',{join:'凭邀请码加入',...(directory.can_create?{create:'创建企业和首个项目'}:{}),...(project?.owner?{add:'在当前企业新建项目'}:{})})+'<div id="workspaceFields"></div>',async d=>{
    const result=d.mode==='join'?await request('!/invitations/accept',{code:d.code}):await request('!/projects',{name:d.name,company:d.company,timezone:d.timezone,tenant_id:d.mode==='add'?project.tenant_id:null})
    box.close();tab='home';await start(result.id);return true
  },'确认')
  const mode=box.querySelector('[name=mode]')
  mode.onchange=()=>$('#workspaceFields').innerHTML=mode.value==='join'?input('code','一次性邀请码','','required'):(mode.value==='create'?input('company','企业名称','','required'):'')+input('name','项目名称','','required')+input('timezone','项目时区','Asia/Shanghai','required')
  mode.onchange()
}
function metrics(s){
  const tiles=[['独立原文',s.total],['负面占比',s.negative_ratio==null?'—':(s.negative_ratio*100).toFixed(1)+'%'],['紧急线索',s.critical],['当前待认领',s.queue],['已超时未认领',s.overdue]]
  const max=Math.max(1,...s.trend.map(x=>x.count))
  return '<div class="cards">'+tiles.map(([k,n],i)=>`<article><small>${k}</small><b class="${i>1&&n?'red':''}">${n}</b></article>`).join('')+'</div>'+
    panel('提及趋势',`<div class="chart">${s.trend.map(x=>`<div><small>${x.count}</small><i style="height:${Math.round(x.count/max*135)}px"></i><small>${x.date.slice(5)}</small></div>`).join('')}</div><p>命中 ${s.hits} 次 · ${s.events} 个事件 · 历史导入 ${s.historical} 条 · 上期 ${s.prior} 条 · 规则回退 ${s.fallback} 条 · 失败或未知任务 ${s.failures} 个 · 期内认领超时 ${s.missed_claims} 单</p>`)+
    panel('来源分布',Object.entries(s.sources).map(([k,v])=>tag(sources[k]+' '+v)).join(' ')||'<p>暂无可展示数据。请核对来源授权和采集状态。</p>')
}
function caseTable(rows,members){
  return table(['风险','预警','责任组','状态','负责人','认领期限',''],rows.map(r=>[tag('L'+r.risk,r.risk===3),esc(r.id.slice(0,8))+' · '+({risk:'风险线索',spike:'声量突增',outage:'来源中断'}[r.kind]||''),esc(r.team),labels[r.status],esc(members[r.owner]||(r.owner?'原成员 '+r.owner:'待认领')),at(r.deadline)+(r.overdue?' '+tag('超时',true):''),button('case','查看',r.id)]))
}
async function page(view,data){
  const manager=role('admin','lead'), admin=role('admin')
  if(view==='home'){
    const s=await request('/overview')
    let html=metrics(s)
    if(!role('viewer')){
      const rows=(await request('/alerts?limit=6')).rows
      const watches=await request('/monitors')
      const warnings=watches.flatMap(w=>Object.entries(w.health).filter(([k,x])=>x.partial||x.status!=='ok').map(([k,x])=>`${w.spec.keyword} · ${sources[k]||k} · ${x.status==='ok'?'结果可能不完整':x.status}`))
      if(warnings.length)html=panel('数据覆盖提示',warnings.map(x=>'<p>'+esc(x)+'</p>').join(''))+html
      if(!watches.length&&manager)html=panel('开始监控','<p>先邀请另一位管理员或项目主管复核来源授权，再创建监控并导入获准内容。</p><div class="actions">'+button('nav','项目成员','members')+button('nav','来源授权','permits')+button('nav','监控任务','watch')+'</div>')+html
      html+=panel('待处理预警',rows.length?caseTable(rows,Object.fromEntries((await request('/members')).map(x=>[x.id,x.name]))):'<p>暂无待处理预警</p>')
    }
    return html
  }
  if(view==='alerts'){
    const rows=await request('/alerts?'+new URLSearchParams({status:filter,cursor,...criteria}))
    const users=Object.fromEntries((await request('/members')).map(x=>[x.id,x.name]))
    const states={mine:'我的待办',open:'待认领',soon:'即将超时',overdue:'已超时',working:'处理中',review:'待复核',closed:'已关闭'}
    const extra=[criteria.team,criteria.language].filter(Boolean).length
    const toolbar='<div class="filters">'+
      select('filter','',states,filter,'全部待办')+
      select('source','',sources,criteria.source,'全部平台')+
      select('sentiment','',{positive:'正面',negative:'负面',neutral:'中立'},criteria.sentiment,'全部情感')+
      select('risk','',{1:'L1 不满',2:'L2 投诉',3:'L3 紧急'},criteria.risk,'全部等级')+
      button('criteria','更多筛选'+(extra?' · '+extra:''),'',extra?'filtered':'')+
      (filter||Object.keys(criteria).length?`<button type="button" data-op="clearFilters" class="plain" aria-label="重置筛选" title="重置筛选">${icon('close',16)}</button>`:'')+
      '</div>'
    const pager=(cursor?button('more','返回首页'):'')+(rows.cursor?button('more','下一页',rows.cursor):'')
    return toolbar+panel('按认领期限排序',caseTable(rows.rows,users))+(pager?'<div class="actions">'+pager+'</div>':'')
  }
  if(view==='watch'){
    const rows=data.watches=await request('/monitors')
    return (manager?'<div>'+primary('watch','新建监控')+'</div>':'')+(rows.map(w=>panel(w.spec.keyword,`<p>${esc(w.spec.team)} · v${w.version} · L${w.spec.threshold} 及以上 · ${w.spec.sources.map(x=>sources[x]).join(' / ')} · ${w.spec.linked?'由原任务同步':w.enabled?'下次采集 '+at(w.due):'手动执行'}</p><div class="actions">${manager&&!w.spec.linked?button('watch','编辑',w.id)+button('run','立即采集',w.id):''}${!role('agent')&&!w.spec.linked?button('import','授权导入',w.id):''}</div><details><summary>采集结果与覆盖缺口</summary>${json(w.health)}</details>`)).join('')||empty('暂无监控任务'))
  }
  if(view==='items'){
    const rows=data.items=await request('/items?offset='+offset)
    return '<div class="actions">'+(offset?button('prevItems','上一页'):'')+(rows.length===50?button('nextItems','下一页'):'')+'</div>'+rows.map(r=>panel(sources[r.source]+' · '+at(r.created),`<div>${tag('L'+r.risk,r.risk===3)} ${tag(r.sentiment)} ${tag(r.analysis?.method||'受限')} ${r.historical?tag('历史导入'):''}</div><div class="wrap">${esc(r.text||'来源未允许展示原文')}</div><div class="actions">${r.url?`<a href="${esc(r.url)}" rel="noreferrer noopener" target="_blank">查看来源</a>`:''}${r.discussion?button('discussion','评论 · L'+r.discussion_risk,r.id):''}${r.text&&!role('agent')?button('review','人工校正',r.id)+button('recheck','重新分析',r.id):''}${role('lead')?button('group','调整分组',r.id)+button('erase','移除',r.id,'danger'):''}</div><details><summary>编号与分析依据</summary>${json(r)}</details>`)).join('')+(rows.length?'':empty('暂无可查看的原文'))
  }
  if(view==='members'){
    const rows=await request('/members')
    return panel('成员列表',(admin?'<div>'+primary('invite','邀请成员')+'</div>':'')+table(['账号','角色','状态',''],rows.map(m=>[esc(m.name),roles[m.role],m.active?'正常':'已停用',admin&&m.id!==directory.user?button('remove','移除',m.id,'danger'):''])))
  }
  if(view==='permits'){
    const rows=await request('/permits')
    return (admin?'<div>'+primary('grant','登记来源授权')+'</div>':'')+panel('授权台账',table(['来源','依据','有效期','状态','操作'],rows.map(g=>[sources[g.source],esc(g.policy.evidence),at(g.expires),tag(g.expires<=Date.now()/1000?'过期':g.approver?'已批准':'待复核'),manager?(!g.approver&&g.author!==directory.user?button('approveGrant','批准',g.id):'')+button('revoke','撤销',g.id,'danger'):''])))+rows.map(g=>'<details><summary>'+sources[g.source]+' · 许可范围</summary>'+json(g.policy)+'</details>').join('')
  }
  if(view==='channels'){
    const rows=await request('/destinations')
    return (admin?'<div>'+primary('channel','新增通知目标')+'</div>':'')+panel('接收目标','<p>由另一位主管或管理员核实后批准，发送测试后由审批人确认收件。群内仅发送脱敏信息。</p>'+table(['名称','渠道','用途','状态','操作'],rows.map(d=>[esc(d.name),providers[d.provider],modes[d.policy.mode],d.enabled?'使用中':d.approver?'待确认收件':'未启用',manager?(!d.approver&&d.author!==directory.user?button('approveDest','批准',d.id):'')+(d.approver?button('testDest','测试',d.id):'')+(d.approver===directory.user&&!d.enabled?button('verifyDest','确认收到',d.id):'')+button('disableDest','停用',d.id,'danger'):''])))
  }
  if(view==='jobs'){
    const rows=await request('/jobs')
    return panel('最近 100 条记录',table(['任务','状态','时间','执行次数',''],rows.map(j=>[kinds[j.kind]||esc(j.kind),tag(labels[j.state]||j.state,['unknown','failed'].includes(j.state)),at(j.created),j.attempt,button('job','详情',j.id)])))
  }
  if(view==='audit'){
    const rows=await request('/audit')
    return panel('最近 200 项操作',rows.map(r=>`<details><summary>${at(r.created)} · ${esc(r.verb)} · ${r.actor?'成员 '+r.actor:'系统'}</summary>${json(r)}</details>`).join('')||'<p>暂无记录</p>')
  }
  if(view==='usage'){
    const u=data.usage=await request('/usage')
    const kinds={items:'独立原文',comments:'评论',models:'模型调用',requests:'平台请求'}
    const h=u.health
    const states={idle:'等待首次采集',ok:'正常',overdue:'采集逾期',authorization_expired:'授权过期',denied:'访问受限',quota:'平台限额',invalid_data:'返回格式异常',network_error:'网络异常',unconfigured:'未配置',platform_error:'平台异常',cli_error:'命令执行失败'}
    const sourceRows=h.sources.map(r=>[esc(r.keyword),sources[r.source],tag(states[r.status]||r.status,r.status!=='ok'&&r.status!=='idle'),
      r.last_ok?at(r.last_ok):'—',r.partial?'部分':'—',r.failures])
    const prices=u.costs.millifen
    const amount=n=>'¥'+(n/100000).toLocaleString('zh-CN',{maximumFractionDigits:5})
    return panel(u.period+' · '+u.contract.plan+' · 项目用量',
      table(['类型','使用量','月额度','成本估算','未计价用量'],Object.entries(kinds).map(([k,n])=>[n,
        (u.usage[k]||0)+(u.warnings.includes(k)?' '+tag('额度预警',true):''),u.contract[k],
        prices[k]==null?'—':amount(prices[k]),u.costs.unpriced[k]||'—']))+
      `<p>合约月费 ${amount((u.contract.fee_cents||0)*1000)} · 已计价成本 ${amount(Object.values(prices).reduce((a,b)=>a+b,0))}，按用量发生时的单价计算。</p>
      <div class="actions">${admin?button('contract','更新合约')+button('statement','冻结月度账单'):''}${manager?button('calendar','值班日历'):''}</div>`)+
      panel('采集与服务状态',tag(h.scheduler?'调度已开启':'调度未开启',!h.scheduler)+'<p>最近 24 小时任务 · '+
        (Object.entries(h.jobs_24h).map(([k,v])=>esc(labels[k]||k)+' '+v).join(' / ')||'暂无')+'</p>'+
        (sourceRows.length?table(['任务','来源','状态','上次成功','覆盖','连续失败'],sourceRows):'<p>暂无独立采集任务，个人任务请在原任务查看。</p>'))+
      panel('合约与日历','<details><summary>查看详情</summary>'+json(u)+'</details>')
  }
  if(view==='reports'){
    const reports=await request('/reports')
    const rows=reports.filter(r=>!r.internal)
    const daily=reports.filter(r=>r.internal).map(r=>{
      const s=r.stats
      const links=s.attention.map(id=>button('case','查看 '+id.slice(0,8),id)).join(' ')
      return panel(r.purpose,'<p>截至 '+at(s.as_of)+' · 站内统计 · 异常采集批次 '+s.collection_gaps+' · 规则版本 '+esc(s.rules.join('、')||'无')+'</p>'+
        metrics(s)+'<p>'+(s.total?'按认领期限列出最多 5 条未结紧急预警':'当天无有效原文，负面占比无可用分母')+'</p>'+links)
    }).join('')
    return (daily||'<p>项目当地时间每天 09:00 生成前一自然日的站内统计，首份日报于创建次日生成。</p>')+(!admin?'<div>'+primary('report','申请导出')+'</div>':'')+panel('脱敏报告','<p>仅包含获准导出的字段，快照 24 小时有效，审批后申请人最多下载三次。</p>'+table(['用途','生成时间','原文数','状态','操作'],rows.map(r=>[esc(r.purpose),at(r.created),r.rows,r.approver?'已批准':'待批准',!r.approver&&manager&&r.author!==directory.user?button('approveReport','批准',r.id):r.approver&&r.author===directory.user?button('download','下载 CSV',r.id):''])))+rows.map(r=>panel(r.purpose,metrics(r.stats))).join('')
  }
}
async function render(){
  if(!project)return
  remember(pid(),tab)
  const n=++seq, data={}
  $('nav').innerHTML=Object.entries(pages).filter(([,p])=>p[2].split(' ').includes(project.role)).map(([k,p])=>`<button data-op="nav" data-id="${k}" aria-current="${k===tab}"><span>${p[0]}</span>${p[1]}</button>`).join('')
  $('h1').textContent=pages[tab][1]
  $('#scope').textContent=project.company+' / '+project.name+' · '+project.timezone+(tab==='home'?' · 近 7 天':'')
  $('#tools').innerHTML=button('refresh','刷新')+(['reports','home'].includes(tab)?button('print','打印'):'')
  main.innerHTML='<p>正在加载…</p>'
  try{
    const html=await page(tab,data)
    if(n===seq){main.innerHTML=html;enhanceControls(main);cache=data}
  }catch(e){if(n===seq)main.innerHTML=empty(esc(errors[e.message]||e.message))}
}
async function openCase(id){
  const row=await request('/alerts/'+id)
  const users=await request('/members')
  const actions={open:{claim:'确认认领',...(role('lead')?{assign:'指派'}:{})},
    working:row.owner===directory.user?{update:'更新进展',submit:'提交复核',transfer:'转交'}:row.nominee===directory.user?{accept:'接受交接'}:{},
    review:role('lead')?{close:'复核结案',return:'退回处理'}:{},
    closed:role('lead')?{reopen:'重新打开'}:{}}
  const can=role('lead','agent'), choices=can?actions[row.status]:{}
  const html=`<p>${tag('L'+row.risk,row.risk===3)} ${labels[row.status]} · ${esc(row.team)} · 第 ${row.cycle} 轮</p>
  <p>负责人 ${esc(users.find(u=>u.id===row.owner)?.name||'待认领')} · 认领期限 ${at(row.deadline)} · 进展期限 ${at(row.follow_due)}</p>
  ${row.items.map(x=>`<article><small>${sources[x.source]} · ${at(x.created)}</small><div class="wrap">${esc(x.text||'受限原文')}</div><small>证据编号 ${x.id}</small></article>`).join('')}
  <details><summary>处置时间线 · ${row.timeline.length} 项</summary>${row.timeline.map(x=>`<p>${at(x.created)} · ${esc(x.verb)} · ${esc(x.detail.note)}</p>`).join('')}</details>`
  if(!can)return modal('预警详情',html)
  const opKey=key()
  modal('预警详情',html+select('action','操作',{...choices,read:'仅标已读'})+'<div id="decision"></div>',async d=>{
    if(d.target)d.target=Number(d.target)
    await request('/alerts/'+id+'/actions',d,'POST',{'If-Match':'"'+row.version+'"','Idempotency-Key':opKey})
  },'确认操作')
  const act=box.querySelector('[name=action]')
  act.onchange=()=>{
    const fields=$('#decision')
    fields.innerHTML=(['assign','transfer'].includes(act.value)?
      select('target','目标成员',Object.fromEntries(users.filter(m=>['agent','lead'].includes(m.role)&&m.active).map(m=>[m.id,m.name]))):'')+
      (act.value==='submit'?select('outcome','结果',{resolved:'已解决',false_positive:'误报',merged:'归并'})+input('evidence','证据或工单编号','','required'):'')+
      (!['claim','read','accept','assign'].includes(act.value)?input('note','处理说明（请勿包含个人信息）','','required'):'')
    enhanceControls(fields)
  }
  act.onchange()
}
const until=()=>new Date(Date.now()+30*86400000).toISOString().slice(0,10)
const asStamp=v=>Math.floor(Date.parse(v+'T00:00:00Z')/1000)
function watch(id){
  const s=cache.watches.find(w=>w.id===id)?.spec||{}
  const fields=input('keyword','主关键词',s.keyword,'required')+check('exact_match','精准匹配关键词与限定词',s.exact_match)+input('alternatives','其他任选词（逗号分隔）',s.alternatives?.join('，'))+input('required','必须同时包含',s.required?.join('，'))+input('excluded','排除词',s.excluded?.join('，'))+
    '<div class="actions">'+Object.entries(sources).map(([k,n])=>check(k,`<img src="/platforms/${k}.png" width="20" height="20" alt="" style="vertical-align:middle"> ${n}`,(s.sources||['zhihu']).includes(k))).join('')+'</div>'+
    input('team','责任组',s.team||'值班组','required')+'<div class="cols">'+input('interval_minutes','间隔（分钟）',s.interval_minutes||60,'type=number min=15 max=1440')+input('pages','抖音最大页数',s.pages||1,'type=number min=1 max=5')+'</div>'+
    select('threshold','预警阈值',{1:'L1 不满',2:'L2 投诉',3:'L3 紧急'},s.threshold||2)+check('spike','检测声量突增',s.spike)+check('enabled','启用定时采集',s.enabled)+button('preview','检查授权和预计请求量')
  const spec=d=>{
    d.sources=Object.keys(sources).filter(k=>d[k]);Object.keys(sources).forEach(k=>delete d[k])
    for(const a of ['alternatives','required','excluded'])d[a]=split(d[a])
    d.threshold=+d.threshold
    return d
  }
  modal(id?'编辑监控':'新建监控',fields,async d=>{await request('/monitors'+(id?'/'+id:''),spec(d),id?'PUT':'POST')})
  box.querySelector('[data-op=preview]').onclick=async()=>{
    try{
      const o=Object.fromEntries(new FormData(box.querySelector('form')))
      const r=await request('/monitors/preview',{spec:spec(o)})
      flash('每天最多 '+r.max_daily_queries+' 次查询。需核实的来源 '+(r.missing.map(x=>sources[x]).join('、')||'无'))
    }catch(e){fail(e)}
  }
}
function grant(){
  modal('登记授权',select('source','来源',sources)+input('evidence','授权文件编号或审批依据','','required')+'<div class="cols">'+input('expires','失效日（UTC 零点）',until(),'type=date required')+input('days','留存天数',30,'type=number min=1 max=365')+'</div>'+
    check('ingest','允许授权导入',true)+check('comments','允许评论导入和研判，撤销此项会清除该来源的项目评论')+check('collect','允许平台检索')+'<div id="credentials"></div>'+check('display','允许展示原文')+check('notify','允许脱敏通知')+check('export','允许统计与编号导出')+select('model','批准的研判方式',{rules:'本地规则',ollama:'Ollama',deepseek:'DeepSeek（外发）'})+check('semantic','允许发送给向量模型')+'<p>更新授权将暂停原授权，需另一人复核。变更后原报告失效。</p>',async d=>{
    if(d.collect)d.credentials={[d.source]:d.source==='douyin'?{device_id:d.device,token:d.secret}:d.secret}
    const s=d.source
    delete d.source;delete d.device;delete d.secret
    d.expires=asStamp(d.expires)
    await request('/permits/'+s,d,'PUT')
  })
  const f=box.querySelector('form')
  f.onchange=({target})=>{
    if(['source','collect'].includes(target.name))$('#credentials').innerHTML=f.elements.collect.checked?input('secret','项目专用密钥或令牌','','type=password required autocomplete=off')+(f.elements.source.value==='douyin'?input('device','设备编号','','required'):''):''
  }
}
function channel(){
  modal('新增通知目标',input('name','目标别名','','required')+select('provider','渠道',providers)+'<div id="credentials"></div>'+select('mode','用途',modes)+input('minimum','最低风险级别',3,'type=number min=0 max=3')+input('team','指定责任组（摘要请留空）')+input('at','每日摘要时间','09:00','type=time required')+input('interval','摘要间隔分钟，0 表示按每日时间',0,'type=number min=0 max=1440')+check('always','批准非值班时段即时外发')+input('approval','接收范围与数据流向批准依据','','required'),async d=>{
    d.credentials={}
    for(const k of root.querySelectorAll('#credentials input')){
      if(k.value)d.credentials[k.name]=k.value
      delete d[k.name]
    }
    await request('/destinations',d)
  })
  const source=box.querySelector('[name=provider]')
  source.onchange=()=>{
    const fields={feishu:['webhook','secret'],dingtalk:['webhook','secret'],email:['recipient'],telegram:['token','chat_id'],bark:['device_key'],ntfy:['topic','token']}
    $('#credentials').innerHTML=(fields[source.value]||['webhook']).map(k=>input(k,k+(k==='secret'?'（可选）':''),'','type=password autocomplete=off '+(k==='secret'?'':'required'))).join('')
  }
  source.onchange()
}
async function action(op,id){
  if(op==='close'){box.close();if(!token())location.href='/';return}
  if(op==='nav'){tab=id;criteria={};filter=cursor='';offset=0;return render()}

  if(op==='logout'){await request('!/account/logout',{});sessionStorage.removeItem('waves.auth');return location.replace('/')}
  if(op==='new')return newProject()
  if(op==='print')return print()
  if(op==='refresh'){main.replaceChildren();return start(pid())}
  if(op==='more'){cursor=id;return render()}
  if(op==='prevItems'||op==='nextItems'){offset+=op==='prevItems'?-50:50;return render()}
  if(op==='case')return openCase(id)
  if(op==='clearFilters'){criteria={};filter=cursor='';return render()}
  if(op==='criteria')return modal('筛选预警',input('team','责任组',criteria.team)+input('language','语言代码',criteria.language),async d=>{
    for(const [k,v] of Object.entries(d)){
      if(v.trim())criteria[k]=v.trim()
      else delete criteria[k]
    }
    cursor=''
  },'应用筛选')
  if(op==='watch')return watch(id)
  if(op==='grant')return grant()
  if(op==='channel')return channel()
  if(op==='mfa'){
    const info=await request('!/account/enroll',{})
    return modal('绑定动态验证码','<p>将下方密钥录入身份验证器。请勿分享或截图。提交后等待下一组验证码再登录。</p><pre>'+esc(info.secret)+'</pre>'+input('code','六位验证码','','required maxlength=6'),async d=>{
      await request('!/account/confirm',{...d,challenge:info.challenge});login();return true
    })
  }
  if(op==='invite')return modal('邀请成员',input('email','成员邮箱','','type=email required')+select('role','角色',roles,'agent'),async d=>{
    const r=await request('/invitations',d)
    modal('一次性邀请码','<p>请通过受控方式交给受邀人。24 小时内有效。新用户可从登录页注册，已有用户可在企业工作区加入项目。</p><pre>'+esc(r.code)+'</pre>')
    return true
  })
  if(op==='import')return modal('导入已授权内容','<p>每批 1 至 30 条 JSON 数据，导入前请核对来源与许可范围。</p><textarea name="posts" required placeholder="粘贴 JSON 数组"></textarea>'+check('historical','历史导入，不建单、不外发',true)+'<details><summary>查看格式</summary>'+json([{source:'zhihu',external_id:'Z-1001',text:'请填写获准导入的原文'}])+'</details>',async d=>{
    const res=await request('/monitors/'+id+'/import?historical='+d.historical,JSON.parse(d.posts))
    modal('导入结果',json(res));return true
  },'确认导入')
  if(op==='discussion'){
    const [key,start]=id.split('/')
    const n=Number(start||0)
    const {items,more}=await request('/items/'+key+'/comments?offset='+n)
    return modal('评论研判 · 按风险排序',table(['内容','情感','等级','点赞'],items.map(r=>[
      (r.parent_id?'↳ ':'')+esc(r.body),{negative:'负面',positive:'正面',neutral:'中立'}[r.sentiment],tag('L'+r.risk,r.risk===3),r.likes??'—']))+
      (n?button('discussion','上一页',key+'/'+(n-50)):'')+(more?button('discussion','下一页',key+'/'+(n+50)):''))
  }
  if(op==='review'){
    const r=cache.items.find(x=>x.id===id)
    return modal('人工校正',input('risk','等级',r.risk,'type=number min=0 max=3')+select('sentiment','情感',{positive:'正面',negative:'负面',neutral:'中立'},r.sentiment)+select('topic','主题',{product:'产品',service:'服务',safety:'安全',price:'价格',other:'其他'},r.topic)+input('reason','理由','','required'),async d=>{await request('/items/'+id+'/review',d)})
  }
  if(op==='group')return modal('调整事件分组',input('target','目标原文编号，留空则拆分')+input('reason','核实依据','','required'),async d=>{await request('/items/'+id+'/group',{...d,target:d.target||null})})
  if(op==='calendar'){
    const val=cache.usage.calendar
    return modal('值班日历','<p>起止相同表示全天值守，分时值班须为同一日且至少一小时。仅对新响应周期生效。</p>'+input('start','开始',val.start||'00:00','type=time')+input('end','结束',val.end||'00:00','type=time')+input('days','星期一至日用 1 至 7 表示',(val.days||[1,2,3,4,5,6,7]).join(',')),async d=>{await request('/calendar',{...d,days:split(d.days).map(Number)},'PUT')})
  }
  if(op==='contract'){
    const u=cache.usage.contract
    const plans={基础版:[5,5,10000,10000,0,10000],专业版:[20,30,100000,200000,10000,50000],企业版:[100,100,500000,1000000,50000,200000]}
    const fields=['seats','watches','items','comments','models','requests']
    modal('更新合约',select('preset','套用额度模板',{'':'保留当前额度',基础版:'基础版',专业版:'专业版',企业版:'企业版'})+
      input('plan','套餐名称',u.plan,'required maxlength=48')+input('order','订单号',u.order,'required')+input('until','终止日（UTC 零点）',u.until?new Date(u.until*1000).toISOString().slice(0,10):until(),'type=date required')+
      Object.entries({items:'每月原文量',comments:'每月评论量',requests:'每月来源请求量',models:'每月模型额度',seats:'席位',watches:'监控数',fee_cents:'月费（分）'}).map(([k,v])=>input(k,v,u[k]||0,'type=number required')).join('')+
      '<p>成本单价按每千次或千条的分数填写。留空为未计价，0 表示免费。</p>'+
      Object.entries({requests_rate:'平台请求',models_rate:'模型调用',comments_rate:'评论'}).map(([k,v])=>input(k,v+'（分 / 千）',u[k]??'','type=number min=0')).join('')+
      check('active','启用项目，停用将暂停任务并撤销审批',cache.usage.active),async d=>{
        delete d.preset
        for(const k of ['requests_rate','models_rate','comments_rate'])if(box.querySelector('[name='+k+']').value==='')d[k]=null
        await request('/contract',{...d,until:asStamp(d.until)},'PUT');box.close();await start(pid());return true
      })
    const f=box.querySelector('form').elements
    f.preset.onchange=()=>{
      const k=f.preset.value
      f.plan.value=k||u.plan
      fields.forEach((field,i)=>{f[field].value=k?plans[k][i]:u[field]})
    }
    return
  }
  if(op==='statement')return modal('冻结历史用量',input('month','账期','','type=month required'),async d=>{modal('月度账单',json(await request('/statements/'+d.month,{})));return true})
  if(op==='report')return modal('申请脱敏报告',input('days','统计天数',7,'type=number min=1 max=90')+check('yesterday','仅汇总前一自然日')+input('purpose','用途与接收人','','required'),async d=>{await request('/reports',d)})
  if(op==='download'){
    const a=document.createElement('a')
    a.href=URL.createObjectURL(await request('/reports/'+id+'/download',{},'POST',{},true))
    a.download='waves-'+id+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
  }
  if(op==='job'){
    const j=await request('/jobs/'+id)
    return modal('执行记录',json(j)+(['failed','unknown'].includes(j.state)&&['test','notify','digest'].includes(j.kind)&&role('lead','admin')?button('retry','重试投递',j.id):''))
  }
  if(op==='run')await request('/monitors/'+id+'/runs',{},'POST',{'Idempotency-Key':key()})
  const ops={
    remove:['/members/'+id,'移除成员并撤销其登录会话','DELETE'],revoke:['/permits/'+id,'撤销授权，停止展示并清理相关原文','DELETE'],
    erase:['/items/'+id,'永久移除这条内容并阻止重新采集','DELETE'],approveGrant:['/permits/'+id+'/approve','已核实来源授权和全部用途'],
    approveDest:['/destinations/'+id+'/approve','已核实目标归属和数据流向'],disableDest:['/destinations/'+id+'/disable','停用并清除目标凭证'],
    verifyDest:['/destinations/'+id+'/verify','已在正确目标实际收到测试消息'],testDest:['/destinations/'+id+'/test','向已审批目标发一条测试消息'],
    retry:['/jobs/'+id+'/retry','重新投递可能导致重复消息，确认重发'],approveReport:['/reports/'+id+'/approve','批准申请人下载本期脱敏报告'],
    recheck:['/items/'+id+'/reanalyze?confirm=true','重新分析可能消耗模型额度，不补发通知']}
  if(ops[op]){
    const [path,msg,m='POST']=ops[op]
    if(!await confirmAction(msg+'？'))return
    await request(path,m==='DELETE'?undefined:{},m)
    if(box.open)box.close()
  }
  await render()
  flash(op==='run'||op==='testDest'?'已进入队列，请在通知与任务记录查看':'已完成')
}
root.addEventListener('click',async e=>{
  const b=e.target.closest('button[data-op]')
  if(!b||b.dataset.op==='preview')return
  b.disabled=true
  try{await action(b.dataset.op,b.dataset.id||'')}catch(e){fail(e)}finally{b.disabled=false}
})
root.addEventListener('change',e=>{
  const el=e.target
  if(el.name==='project'){tab='home';cache={};criteria={};filter=cursor='';offset=0;main.replaceChildren();seq++;start(el.value).catch(fail)}
  if(el.hasAttribute('data-filter')){
    if(el.name==='filter')filter=el.value
    else if(!el.value)delete criteria[el.name]
    else criteria[el.name]=el.value
    cursor=''
    render()
  }
})
start().catch(fail)
}
