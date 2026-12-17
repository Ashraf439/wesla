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
  let scrollIdle;
  page.addEventListener('scroll', () => {
    page.classList.add('news-moving');
    clearTimeout(scrollIdle);
    scrollIdle = setTimeout(() => page.classList.remove('news-moving'), 240);
  }, {passive:true});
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
  // Original editorial illustrations stay visible behind loading or broken photos.
  const motifs = {
    Finance: '<path d="M-86 -30 L0 -76 86 -30Z M-74 -16H74 M-77 52H77 M-88 66H88 M-60 -15V50 M-30 -15V50 M0 -15V50 M30 -15V50 M60 -15V50"/>',
    AI: '<rect x="-54" y="-54" width="108" height="108" rx="18"/><path d="M-29 -54V-75 M0 -54V-75 M29 -54V-75 M-29 54V75 M0 54V75 M29 54V75 M54 -29H75 M54 0H75 M54 29H75 M-54 -29H-75 M-54 0H-75 M-54 29H-75 M0 -32Q0 0 32 0 Q0 0 0 32 Q0 0 -32 0 Q0 0 0 -32Z"/>',
    Health: '<path d="M0 68 C-158 -32 -51 -103 0 -43 C51 -103 158 -32 0 68Z M-94 0H-28L-11 -22 9 24 25 0H94"/>',
    Education: '<path d="M-96 -24L0 -65 96 -24 0 17Z M-61 -6V33Q0 81 61 33V-6 M96 -24V38"/>',
    India: '<path d="M-85 68H85 M-61 66V-24H61V66 M-71 -25H71V-42H-71Z M-31 66V27A31 31 0 0 1 31 27V66 M-48 -43V-61H48V-43 M-17 -62V-73H17V-62"/>',
    'Culture & sport': '<path d="M-49 -62H49Q49 27 0 27Q-49 27 -49 -62Z M-47 -45H-83Q-83 5 -33 5 M47 -45H83Q83 5 33 5 M0 27V62 M-39 62H39"/>',
    Environment: '<path d="M-47 43 Q-99 -36 76 -73 Q74 90 -47 43L38 -35 M-47 43L-73 70"/>',
    World: '<circle r="70"/><ellipse rx="34" ry="70"/><path d="M-70 0H70 M-58 -38H58 M-58 38H58"/>'
  };
  function illustration(item) {
    const hue = [...item.title].reduce((n,c) => n+c.charCodeAt(0),0)%90+162;
    const art = motifs[item.topic] || (item.topic === 'Technology' ? motifs.AI : motifs.World);
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 320"><defs><linearGradient id="sky" x2="1" y2="1"><stop stop-color="#101c34"/><stop offset="1" stop-color="hsl('+hue+',65%,44%)"/></linearGradient><pattern id="dots" width="16" height="16" patternUnits="userSpaceOnUse"><circle cx="4" cy="4" r="1.3" fill="#fff" opacity=".22"/></pattern></defs><rect width="640" height="320" fill="url(#sky)"/><path fill="url(#dots)" d="M0 0H640V320H0Z"/><circle cx="320" cy="160" r="117" fill="#071427" fill-opacity=".35" stroke="#ffffff55"/><g fill="none" stroke="#ffffff44"><ellipse cx="320" cy="160" rx="356" ry="114" transform="rotate(-22 320 160)"/><circle cx="320" cy="160" r="144"/></g><circle cx="454" cy="108" r="10" fill="#ffb663"/><circle cx="197" cy="235" r="7" fill="#4cf7df"/><g transform="translate(320 160)" stroke="white" stroke-width="6" stroke-linecap="round" stroke-linejoin="round" fill="none">'+art+'</g></svg>';
    return 'url("data:image/svg+xml,' + encodeURIComponent(svg) + '")';
  }
  function card(item) {
    const article = node('article');
    const cover = node('div', '', 'news-cover');
    cover.style.setProperty('--hue', (sections.indexOf(item.topic)*41 + 99) % 360);
    cover.setAttribute('aria-hidden','true');
    cover.style.backgroundImage = illustration(item);
    if (item.image) {
      const img = new Image();
      img.alt = '';
      img.loading = 'lazy';
      img.referrerPolicy = 'no-referrer';
      img.onload = () => {
        if (img.naturalWidth < 150 || img.naturalHeight < 80) img.remove();
        else img.classList.add('loaded');
      };
      img.onerror = () => img.remove();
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
    if (local > 1) cover.append(node('small',local === 3 ? areaCity : 'Mentions ' + areaState + ' region','news-local'));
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
    article.append(cover,body);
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
