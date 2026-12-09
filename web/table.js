const el = id => document.getElementById(id)
let epoch = 0, player = null, rid = null, timer, busy = false
let displayedRun = null
const keys = new Map()
const notice = text => {el('notice').textContent = text}
const saved = () => 'beacon.run.' + player.user_id
async function api(path, method='GET', body) {
  const headers = {}, signature = [player?.user_id,path,JSON.stringify(body)].join('|')
  if (method === 'POST' && path.startsWith('/runs')) {
    if (!keys.has(signature)) keys.set(signature,crypto.randomUUID())
    headers['Idempotency-Key'] = keys.get(signature)
  }
  if(body) headers['Content-Type']='application/json'
  const res = await fetch(path,{method,headers,body:body && JSON.stringify(body)})
  if(res.status < 500) keys.delete(signature)
  if(res.status === 401 && player) session(null)
  if(!res.ok) {
    const err = new Error(({401:'Проверьте имя и пароль.',404:'Прохождение недоступно.',409:'Состояние изменилось или имя уже занято.',422:'Проверьте введённые данные.'})[res.status] || 'Сервис временно недоступен.')
    err.status = res.status
    throw err
  }
  return res.status === 204 ? null : res.json()
}
async function action(fn) {
  if(busy) return
  busy=true; notice('')
  try {await fn()} catch(e){notice(e.message)} finally {busy=false}
}
function session(user) {
  epoch++; clearTimeout(timer); keys.clear(); player=user; rid=null
  el('welcome').hidden=!!user; el('table').hidden=!user; el('account').hidden=!user
  el('player').textContent=user?.username || ''; el('pass').value=''; el('journal').replaceChildren()
  el('sheet').replaceChildren(); el('reading').hidden=true; el('words').value=''; el('move').hidden=true
  displayedRun=null
  for(const id of ['hero','role','bio','goal','briefing','knowledge','note']) el(id).replaceChildren()
  for(const id of ['mission','background','discoveries']) el(id).hidden=true
  el('scene').textContent='Погасший маяк'; el('description').textContent='Из порта пришёл вызов по радио. В тумане к острову подходит шхуна.'
  el('start').hidden=false; el('start').textContent='Начать приключение'
  if(user) {rid=localStorage.getItem(saved()); if(rid) refresh()}
}
function node(tag,text,cls) {
  const n=document.createElement(tag); n.textContent=text; if(cls)n.className=cls; return n
}
function decision(t,op,title,edit=false) {
  const b=node('button',title)
  b.onclick=()=>action(async()=>{
    const active=epoch
    try {await api('/runs/'+rid+'/turns/'+t.turn_id+'/'+op,'POST')}
    finally {if(active===epoch) await refresh()}
    if(edit && active===epoch) {el('words').value=t.input.text; el('kind').value='action'; el('words').focus()}
  })
  return b
}
function entry(t) {
  const e=node('section','','entry')
  e.append(node('span',t.input.mode==='action'?'Действие':'Вопрос','meta'),node('p',t.input.text))
  if(t.proposal) {
    e.append(node('strong',t.proposal.label+(t.proposal.dc===null?' · без броска':' · сложность '+t.proposal.dc)),node('br',''),
      decision(t,'confirm','Подтвердить'),decision(t,'cancel','Исправить',true),decision(t,'cancel','Отменить'))
  }
  if(t.outcome && t.outcome.die!==null) e.append(node('p','Бросок '+t.outcome.die+' + '+t.outcome.bonus+' = '+t.outcome.total+' · '+(t.outcome.success?'успех':'неудача')))
  const statuses={queued:'Мастер обдумывает реплику…',applied:'Мастер описывает исход…',cancelled:'Действие отменено',stale:'Мир изменился. Отправьте реплику заново.',failed:'Ответ не получен. Попробуйте ещё раз.'}
  e.append(node('p',t.text || t.answer?.text || statuses[t.status] || ''))
  const arrival=t.outcome?.scene_entry
  if(arrival){
    const fragment=node('section','','scene-entry')
    fragment.append(node('h3',arrival.title),node('p',arrival.description))
    e.append(fragment)
  }
  if(t.answer?.sources.length) e.append(node('small','Источники: '+t.answer.sources.join(', '),'meta'))
  return e
}
async function refresh() {
  const active=epoch,id=rid
  clearTimeout(timer)
  if(!id) return
  try {
    const [world,turns]=await Promise.all([api('/runs/'+id),api('/runs/'+id+'/turns')])
    if(active!==epoch || rid!==id) return
    const state=world.state
    const v=world.view
    el('start').hidden=!state.ending && world.revision>=4
    el('start').textContent=world.revision<4?'Начать новую редакцию':'Новое приключение'
    el('scene').textContent=v.ending || v.title
    el('description').textContent=v.description
    el('hero').textContent=v.hero.name; el('role').textContent=v.hero.role; el('bio').textContent=v.hero.bio
    el('goal').textContent=v.hero.goal; el('mission').hidden=!!state.ending
    el('briefing').textContent=v.briefing || ''; el('background').hidden=!v.briefing
    if(displayedRun!==id){
      el('background').open=world.version===0
      el('reading').open=false
      displayedRun=id
    }
    el('knowledge').replaceChildren(...v.knowledge.map(f=>node('li',f)))
    el('discoveries').hidden=!v.knowledge.length
    const rows=[['Состояние',v.condition],['Ловкость',(state.dex>=0?'+':'')+state.dex],
      ['В сумке',v.inventory.join(' · ') || 'Пусто']]
    el('sheet').replaceChildren(...rows.flatMap(([label,value])=>[node('dt',label),node('dd',value)]))
    el('reading').hidden=!v.reading
    el('note').textContent=v.reading || ''
    const journal=el('journal')
    const atEnd=journal.scrollHeight-journal.scrollTop-journal.clientHeight<24
    journal.replaceChildren(...turns.map(entry))
    if(atEnd) journal.scrollTop=journal.scrollHeight
    el('move').hidden=!!state.ending
    if(turns.some(t=>['queued','applied'].includes(t.status))) timer=setTimeout(refresh,1000)
  } catch(e) {
    if(active!==epoch) return
    notice(e.message)
    if(e.status===404){localStorage.removeItem(saved());rid=null;el('start').hidden=false}
    else if(player) timer=setTimeout(refresh,2500)
  }
}
el('mode').onchange=()=>{
  const reg=el('mode').value==='register'
  el('pass').autocomplete=reg?'new-password':'current-password'
  el('auth').querySelector('button').textContent=reg?'Создать аккаунт':'Войти'
  notice(reg?'Имя: 3–32 знака (a–z, цифры, _). Пароль: от 10 символов.':'')
}
el('auth').onsubmit=e=>{e.preventDefault();action(async()=>session(await api('/auth/'+el('mode').value,'POST',{username:el('nameField').value,password:el('pass').value})))}
el('leave').onclick=()=>action(async()=>{await api('/auth/logout','POST');session(null)})
el('start').onclick=()=>action(async()=>{const r=await api('/runs','POST');rid=r.run_id;localStorage.setItem(saved(),rid);await refresh()})
el('kind').onchange=()=>{el('words').placeholder=el('kind').value==='action'?'Что ты делаешь?':'Что ты хочешь узнать?'}
el('move').onsubmit=e=>{e.preventDefault();action(async()=>{await api('/runs/'+rid+'/turns','POST',{mode:el('kind').value,text:el('words').value});el('words').value='';await refresh()})}
api('/auth/me').then(session).catch(()=>session(null))
