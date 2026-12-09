import {resetReveal, reveal} from './reveal.js'
const el = id => document.getElementById(id)
let epoch = 0, player = null, rid = null, timer, busy = false
let displayedRun = null, sceneKey = null, freshRun = null, refreshNumber = 0
const keys = new Map()
const notice = text => {el('notice').textContent = text}
const saved = () => el('adventure').value + '.run.' + player.user_id
const selectionKey = () => 'table.adventure.' + player.user_id
const stories = {
  beacon: {title:'Погасший маяк', revision:5, intro:'Из порта пришёл вызов по радио. В тумане к острову подходит шхуна.'},
  backrooms: {title:'Backrooms · Нулевой этаж', revision:2, intro:'Последняя доставка смены. Клиент ждёт с пиццей на подземной парковке, у лифта.'}
}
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
  busy=true; el('adventure').disabled=true; notice('')
  try {await fn()} catch(e){notice(e.message)} finally {busy=false; el('adventure').disabled=false}
}
function session(user) {
  epoch++; clearTimeout(timer); keys.clear(); player=user; rid=null
  el('welcome').hidden=!!user; el('table').hidden=!user; el('account').hidden=!user
  el('player').textContent=user?.username || ''; el('pass').value=''; el('journal').replaceChildren()
  el('sheet').replaceChildren(); el('reading').hidden=true; el('words').value=''; el('move').hidden=true
  if(user){
    const last=localStorage.getItem(selectionKey())
    el('adventure').value=Object.hasOwn(stories,last)?last:localStorage.getItem('beacon.run.'+user.user_id)?'beacon':'backrooms'
  }
  showAdventure()
}
function showAdventure(){
  resetReveal(); sceneKey=null; freshRun=null; epoch++; clearTimeout(timer); displayedRun=null; rid=null
  const which=el('adventure').value, story=stories[which]
  el('kind').value=which==='backrooms'?'action':'question'; el('kind').onchange()
  document.body.dataset.story=player?which:''
  document.title=el('table-title').textContent=player?story.title:'Игровой стол'
  el('sheet').replaceChildren(); el('journal').replaceChildren(); el('words').value=''
  el('reading').hidden=true; el('move').hidden=true
  for(const id of ['hero','role','bio','goal','briefing','knowledge','note']) el(id).replaceChildren()
  for(const id of ['mission','background','discoveries','routes']) el(id).hidden=true
  el('scene').textContent=story.title; el('description').textContent=story.intro
  el('start').hidden=false; el('start').textContent='Начать приключение'
  if(player) {rid=localStorage.getItem(saved()); if(rid) refresh()}
}
el('adventure').onchange=()=>{localStorage.setItem(selectionKey(),el('adventure').value); notice(''); showAdventure()}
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
function entry(t, animate, onFrame, changedScene) {
  const parts=[]
  const e=node('section','','entry')
  e.append(node('span',t.input.mode==='action'?'Действие':'Вопрос','meta'),node('p',t.input.text))
  if(t.proposal) {
    e.append(node('strong',t.proposal.label+(t.proposal.dc===null?' · без броска':' · сложность '+t.proposal.dc)),node('br',''),
      decision(t,'confirm','Подтвердить'),decision(t,'cancel','Исправить',true),decision(t,'cancel','Отменить'))
  }
  function appendPart(text, cls) {
    const element=node('p',animate?'':text,cls)
    e.append(element)
    if(animate) parts.push([element,text])
  }
  if(t.status==='narrated' && t.outcome?.die!=null) appendPart('Бросок '+t.outcome.die+' + '+t.outcome.bonus+' = '+t.outcome.total+' · '+(t.outcome.success?'успех':'неудача'))
  if(t.status==='narrated' && t.outcome?.effect.damage) appendPart('Потеря здоровья: −'+t.outcome.effect.damage,'injury')
  const statuses={queued:'Мастер обдумывает реплику…',applied:'Мастер описывает исход…',cancelled:'Действие отменено',stale:'Мир изменился. Отправьте реплику заново.',failed:'Ответ не получен. Попробуйте ещё раз.'}
  const reply=t.text || t.answer?.text
  const response=node('p',animate && reply?'':reply || statuses[t.status] || '')
  e.append(response)
  if(animate && reply) parts.push([response,reply])
  const arrival=t.outcome?.scene_entry || changedScene
  if(arrival && t.status==='narrated'){
    const fragment=node('section','','scene-entry')
    const description=node('p',animate?'':arrival.description)
    const title=node('h3',animate?'':arrival.title)
    fragment.append(title,description)
    if(animate) parts.push([title,arrival.title],[description,arrival.description])
    e.append(fragment)
  }
  if(t.answer?.sources.length) e.append(node('small','Источники: '+t.answer.sources.join(', '),'meta'))
  if(parts.length) reveal(parts,{onFrame,scene:!!arrival})
  e.dataset.status=t.status; e.dataset.turn=t.turn_id
  return e
}
async function refresh() {
  const active=epoch,id=rid, request=++refreshNumber
  clearTimeout(timer)
  if(!id) return
  try {
    const [world,turns]=await Promise.all([api('/runs/'+id),api('/runs/'+id+'/turns')])
    if(active!==epoch || rid!==id || request!==refreshNumber) return
    const state=world.state
    const v=world.view
    const latest=stories[world.adventure].revision
    el('start').hidden=!state.ending && world.revision>=latest
    el('start').textContent=world.revision<latest?'Начать новую редакцию':'Новое приключение'
    const opening=displayedRun!==id
    const animate=!opening || freshRun===id
    if(opening){resetReveal();sceneKey=null;el('journal').replaceChildren()}
    el('hero').textContent=v.hero.name; el('role').textContent=v.hero.role; el('bio').textContent=v.hero.bio
    el('goal').textContent=v.hero.goal; el('mission').hidden=!!state.ending
    if(opening) el('briefing').textContent=v.briefing || ''; el('background').hidden=!v.briefing
    if(displayedRun!==id){
      el('background').open=world.version===0
      el('reading').open=false
      displayedRun=id
    }
    el('knowledge').replaceChildren(...v.knowledge.map(f=>node('li',f)))
    el('discoveries').hidden=!v.knowledge.length
    const rows=[['Состояние',v.condition],state.hp===undefined?['Ловкость',(state.dex>=0?'+':'')+state.dex]:['Здоровье',state.hp+' / 3'],
      ['В сумке',v.inventory.join(' · ') || 'Пусто']]
    el('routes').hidden=!v.map
    el('visited').replaceChildren(...(v.map || []).flatMap(room=>[node('dt',room.room),node('dd',room.neighbors.join(' · ') || 'Соседние комнаты пока не исследованы')]))
    el('exits').replaceChildren(...(v.exits || []).map(label=>{
      const b=node('button',label)
      b.onclick=()=>{el('kind').value='action'; el('kind').onchange(); el('words').value=label; el('move').requestSubmit()}
      return b
    }))
    el('sheet').replaceChildren(...rows.flatMap(([label,value])=>[node('dt',label),node('dd',value)]))
    el('reading').hidden=!v.reading
    el('note').textContent=v.reading || ''
    const journal=el('journal')
    const atEnd=journal.scrollHeight-journal.scrollTop-journal.clientHeight<24
    const rowsById=new Map([...journal.children].map(row=>[row.dataset.turn,row]))
    let follow=atEnd
    const scroll=()=>{
      if(follow) journal.scrollTop=journal.scrollHeight
    }
    journal.onscroll=()=>{follow=journal.scrollHeight-journal.scrollTop-journal.clientHeight<24}
    const heading=v.ending || v.title
    const key=JSON.stringify([heading,v.description])
    el('scene').textContent=heading
    el('description').textContent=v.description
    if(opening && world.version===0){
      const intro=node('section','','entry')
      const parts=[]
      for(const [tag,text] of [['p',v.briefing],['h3',heading],['p',v.description]]){
        if(!text) continue
        const part=node(tag,animate?'':text)
        intro.append(part)
        parts.push([part,text])
      }
      journal.append(intro)
      if(animate) reveal(parts,{scene:true,onFrame:scroll})
    }
    for(const t of turns){
      const old=rowsById.get(t.turn_id)
      if(old?.dataset.status===t.status) continue
      const changed=!opening && sceneKey!==key && t.status==='narrated' && t.base_version+1===world.version
      const next=entry(t,animate,scroll,changed?{title:heading,description:v.description}:null)
      if(old) old.replaceWith(next)
      else journal.append(next)
    }
    if(!turns.some(t=>t.status==='applied')) sceneKey=key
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
el('start').onclick=()=>action(async()=>{const r=await api('/runs','POST',{adventure:el('adventure').value});rid=r.run_id;freshRun=rid;localStorage.setItem(saved(),rid);await refresh()})
el('kind').onchange=()=>{el('words').placeholder=el('kind').value==='action'?'Что ты делаешь?':'Что ты хочешь узнать?'}
el('move').onsubmit=e=>{e.preventDefault();action(async()=>{await api('/runs/'+rid+'/turns','POST',{mode:el('kind').value,text:el('words').value});el('words').value='';await refresh()})}
api('/auth/me').then(session).catch(()=>session(null))
