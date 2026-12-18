(() => {
  const byId = id => document.getElementById('news-' + id);
  const grid = byId('grid'), more = byId('more'), topics = byId('topics');
  const status = byId('status'), end = byId('end');
  const sections = ['For you','India','AI','Nearby','Latest','Trending','World','Foreign affairs','Finance','Health','Education','Science','Technology','Environment','Culture & sport'];
  let selected = 'For you', data, rows = [], visible = 0, timer, busy = false;
  const node = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  const page = document.getElementById('news');
  let city = '', state = '', places, locationRequest = 0;
  try {
    const saved = JSON.parse(localStorage.getItem('wesla.news.area'));
    if (typeof saved?.city === 'string' && typeof saved.state === 'string') ({city,state} = saved);
  } catch {}
  let areaCity = city, areaState = state, stateCities = [], cityDB;
  const placeLabel = () => [areaCity,areaState].filter(Boolean).join(', ');
  function preview() {
    areaCity = byId('place').hidden ? city : byId('city').value.trim();
    areaState = byId('place').hidden ? state : byId('state').value.trim();
    stateCities = [];
    if (cityDB && areaState) {
      const code = Object.keys(cityDB.states).find(k =>
        cityDB.states[k].toLowerCase() === areaState.toLowerCase());
      if (code) stateCities = cityDB.cities.filter(([name,k]) => k === code && name.length >= 5)
        .map(([name]) => normalize(name));
    }
    render(true);
  }
  const updatePlace = () => {
    locationRequest++;
    byId('location').textContent = [city,state].filter(Boolean).join(', ') || 'Choose location';
    byId('city').value = city;
    byId('state').value = state;
    byId('location').setAttribute('aria-expanded','false');
    byId('place').hidden = true;
    byId('hint').textContent = '';
  };
  updatePlace();
  function cities() {
    if (!places) places = fetch('/assets/india.json').then(r => r.json()).then(db => {
      for (const name of Object.values(db.states).sort()) byId('states').append(new Option(name));
      cityDB = db;
      preview();
      return db;
    }).catch(err => { places = null; throw err; });
    return places;
  }
  byId('location').onclick = () => {
    if (!byId('place').hidden) {
      updatePlace();
      preview();
      return;
    }
    byId('place').hidden = false;
    byId('location').setAttribute('aria-expanded','true');
    cities().catch(() => {});
  };
  byId('detect').onclick = async () => {
    const request = ++locationRequest;
    const hint = byId('hint');
    hint.textContent = 'Finding a nearby city…';
    byId('detect').disabled = true;
    try {
      const {coords} = await new Promise((resolve,reject) =>
        navigator.geolocation.getCurrentPosition(resolve,reject,{timeout:10000,maximumAge:600000}));
      const db = await cities();
      if (request !== locationRequest) return;
      let closest, distance = 35;
      for (const [name,code,lat,lon] of db.cities) {
        const km = 111.2 * Math.hypot(lat-coords.latitude,(lon-coords.longitude)*Math.cos(lat*Math.PI/180));
        if (km < distance) { distance = km; closest = [name,db.states[code]]; }
      }
      if (!closest || coords.accuracy > 50000) throw Error();
      [byId('city').value,byId('state').value] = closest;
      selected = 'Nearby';
      preview();
      hint.textContent = 'Previewing nearby coverage. Select Apply to remember this place.';
    } catch {
      if (request !== locationRequest) return;
      hint.textContent = 'Couldn’t suggest a nearby city. Enter your location manually.';
    } finally { byId('detect').disabled = false; }
  };
  for (const input of [byId('city'),byId('state')]) input.oninput = () => {
    locationRequest++;
    selected = 'Nearby';
    byId('hint').textContent = 'Select Apply to remember this place.';
    preview();
  };
  byId('place').onsubmit = e => {
    e.preventDefault();
    city = byId('city').value.trim();
    state = byId('state').value.trim();
    try {
      if (city || state) localStorage.setItem('wesla.news.area',JSON.stringify({city,state}));
      else localStorage.removeItem('wesla.news.area');
    } catch {}
    updatePlace();
    selected = city || state ? 'Nearby' : 'For you';
    topics.scrollLeft = 0;
    preview();
  };
  byId('clear').onclick = () => {
    byId('city').value = byId('state').value = '';
    byId('place').requestSubmit();
  };
  const normalize = text => ' ' + text.toLowerCase().replace(/[^\p{L}\p{M}\d]+/gu,' ').trim() + ' ';
  function proximity(s) {
    const text = normalize(s.title + ' ' + s.summary);
    if (areaCity && text.includes(normalize(areaCity))) return 3;
    if (areaState && text.includes(normalize(areaState))) return 2;
    if (s.india && stateCities.some(name => text.includes(name))) return 2;
    return s.india ? 1 : 0;
  }
  const when = new Intl.DateTimeFormat('en-IN', {
    day:'numeric',month:'short',year:'numeric',hour:'numeric',minute:'2-digit',timeZoneName:'short'
  });
  function card(item) {
    const article = node('article');
    // A story shows its own photo when it has a usable one, and no picture otherwise.
    let cover = null;
    if (item.image) {
      cover = node('div', '', 'news-cover');
      cover.setAttribute('aria-hidden','true');
      const img = new Image();
      img.alt = '';
      img.loading = 'lazy';
      img.referrerPolicy = 'no-referrer';
      img.onload = () => {
        if (img.naturalWidth < 150 || img.naturalHeight < 80) cover.remove();
        else img.classList.add('loaded');
      };
      img.onerror = () => cover.remove();
      img.src = item.image;
      cover.append(img);
    }
    const body = node('div', '', 'news-body');
    const date = new Date(item.at*1000);
    const time = node('time', (item.updated ? 'Updated ' : 'Published ') + when.format(date));
    time.dateTime = date.toISOString();
    time.title = date.toLocaleString();
    const meta = node('div',item.topic,'news-meta');
    meta.append(time);
    const local = proximity(item);
    if (local > 1) meta.append(node('span',local === 3 ? areaCity : 'Mentions ' + areaState + ' region','news-local'));
    const link = node('a', item.source + ' ↗');
    link.href = item.url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    body.append(meta, node('h2',item.title));
    if (item.summary) {
      const summary = item.summary.replace(/([.!?])\s+(The|A|An|This|It|In)$/, '$1');
      body.append(node('p',summary.replace(/([.!?])\s+\w{1,10}(\u2026|\.{3})$/, '$1')));
    }
    body.append(link);
    if (cover) article.append(cover);
    article.append(body);
    return article;
  }
  function updateEnd() {
    end.textContent = !more.hidden ? '' : data?.loading ? 'Checking for more stories…' :
      visible ? 'Showing all ' + visible + ' stories available in this view from the last 24 hours.' :
      'No recent stories in this section.';
  }
  function load(count = 9) {
    rows.slice(visible, visible + count).forEach(row => grid.append(card(row)));
    visible = grid.childElementCount;
    more.hidden = visible >= rows.length;
    updateEnd();
    if (!more.hidden) requestAnimationFrame(() => {
      if (location.hash === '#news' && more.getBoundingClientRect().top < innerHeight + 250) load();
    });
  }
  new IntersectionObserver(entries => {
    if (entries[0].isIntersecting && !more.hidden) load();
  }, {rootMargin:'300px'}).observe(more);
  more.onclick = () => load();
  function render(reset) {
    for (const button of topics.children) button.setAttribute('aria-pressed', button.textContent === selected);
    if (!data) return;
    const stories = [...data.stories].sort((a,b) => b.at-a.at);
    let nearbyNote = '';
    let next = stories.filter(s => selected === 'Latest' || s.topic === selected);
    if (selected === 'For you') {
      next = stories.sort((a,b) => proximity(b)-proximity(a));
    } else if (selected === 'India') next = stories.filter(s => s.india);
    else if (selected === 'AI') next = stories.filter(s => s.ai);
    else if (selected === 'Nearby') {
      next = stories.filter(s => proximity(s)>1).sort((a,b) => proximity(b)-proximity(a));
      if (next.length) {
        const local = next.filter(s => proximity(s) === 3).length;
        nearbyNote = [
          areaCity && (local ? local + ' mentioning ' + areaCity : 'No direct matches for ' + areaCity),
          areaState && (next.length-local) + ' mentioning ' + areaState + ' or its cities'
        ].filter(Boolean).join(' · ');
      } else {
        next = stories.filter(s => s.india);
        const fallback = next.length ? 'Showing India news.' : 'Showing global news.';
        if (!next.length) next = stories;
        nearbyNote = (placeLabel() ? 'No matches for ' + placeLabel() + ' in the last 24 hours. ' :
          'Choose a location for local coverage. ') + (next.length ? fallback : '');
      }
    }
    else if (selected === 'World') next = stories.filter(s => !s.india);
    if (selected === 'Trending') {
      // Rank by distinct publishers covering each topic, breaking ties by recency.
      const sources = new Map();
      for (const s of stories) {
        if (!sources.has(s.topic)) sources.set(s.topic,new Set());
        sources.get(s.topic).add(s.source);
      }
      next = [...stories].sort((a,b) => sources.get(b.topic).size - sources.get(a.topic).size);
    }
    const notes = {
      'For you': placeLabel() ? 'Prioritising ' + placeLabel() + ', then India and the world.' : 'India first, followed by global news.',
      Nearby: nearbyNote,
      Trending: 'Topics covered by more official publishers appear first.'
    };
    byId('rank').textContent = notes[selected] || '';
    byId('rank').hidden = !notes[selected];
    if (!reset && rows.length && JSON.stringify(rows) === JSON.stringify(next)) return updateEnd();
    rows = next;
    const count = reset ? 9 : Math.max(9,visible);
    visible = 0;
    grid.replaceChildren();
    load(count);
  }
  for (const section of sections) {
    const button = node('button', section);
    button.onclick = () => {
      selected = section;
      if (topics.scrollWidth > topics.clientWidth) {
        topics.scrollLeft += button.getBoundingClientRect().left - topics.getBoundingClientRect().left
          - (topics.clientWidth - button.offsetWidth)/2;
      }
      if (section === 'Nearby' && !placeLabel() && byId('place').hidden) byId('location').click();
      document.getElementById('news').scrollTo({top:0, behavior:'instant'});
      render(true);
    };
    topics.append(button);
  }
  async function poll() {
    clearTimeout(timer);
    if (location.hash !== '#news' || document.hidden || busy) return;
    busy = true;
    try {
      const response = await fetch('/api/news',{cache:'no-store',signal:AbortSignal.timeout(10000)});
      if (!response.ok) throw Error();
      const first = !data;
      data = await response.json();
      status.textContent = data.loading ? 'Checking official sources…' :
        data.failed === data.total ? 'Sources unavailable. Retrying shortly.' :
        'Checked ' + new Date(data.checked*1000).toLocaleTimeString([], {hour:'numeric',minute:'2-digit'}) +
        ' · ' + data.stories.length + ' stories · ' + (data.total-data.failed) + ' of ' + data.total +
        ' feeds checked' + (data.next_check ? ' · Next check ' + new Date(data.next_check*1000)
          .toLocaleTimeString([], {hour:'numeric',minute:'2-digit'}) : ' · Refreshes hourly');
      render(first);
    } catch {
      status.textContent = 'Unable to reach Wesla. Retrying shortly.';
      if (data) {
        data.stories = data.stories.filter(s => s.at*1000 > Date.now()-86400000);
        render(false);
      }
    } finally {
      busy = false;
      timer = setTimeout(poll, data?.loading || !data ? 3000 : 30000);
    }
  }
  addEventListener('hashchange',poll);
  document.addEventListener('visibilitychange',poll);
  if (state) cities().catch(() => {});
  poll();
})();
