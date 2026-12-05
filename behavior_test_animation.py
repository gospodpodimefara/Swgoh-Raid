import json, re
from pathlib import Path
from playwright.sync_api import sync_playwright

HTML = Path(__file__).with_name('index.html').read_text()
names = sorted(set(re.findall(r"'([^']+)'", HTML[HTML.index('const RAID_TEAMS'):HTML.index('const ORD =')])))
names = [n for n in names if n and n not in {'sith','rebels','bh','isb','glnr','carson','ls','ds','high','low'}]

def unit(name, tier=2):
    if tier == 0: return {'name':name,'owned':True,'stars':4,'gear':1,'relic':0,'level':85,'zetas':{'have':0},'icons':[]}
    if tier == 1: return {'name':name,'owned':True,'stars':7,'gear':12,'relic':0,'level':85,'zetas':{'have':0},'icons':[]}
    relic = {2:2,3:4,4:6,5:8,6:9,7:10}[tier]
    return {'name':name,'owned':True,'stars':7,'gear':13,'relic':relic,'level':85,'zetas':{'have':0},'icons':[]}

def blank():
    return {n:{'name':n,'owned':False,'stars':0,'gear':1,'relic':0,'icons':[]} for n in names}

def run_browser(label, roster, callback):
    profile={'name':'Test Player','title':'Test Title','league':'KYBER','guild':{'name':'Test Guild','icon':'','iconUrl':'','members':50},'icon':'','portrait':'','code':'123456789'}
    raid={'units':roster,'unmatched':[],'zetaData':True}
    errors=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True, executable_path='/usr/bin/chromium', args=['--no-sandbox'])
        page=browser.new_page()
        
        page.on('pageerror', lambda e: errors.append(str(e)))
        mock = f"window.fetch = async (url) => ({{ ok: true, json: async () => String(url).includes('/api/raid/') ? {json.dumps(raid)} : {json.dumps(profile)} }});"
        page.set_content(re.sub(r'<link[^>]+fonts\.(?:googleapis|gstatic)[^>]*>', '', HTML).replace('<script>', '<script>\n' + mock, 1), wait_until='domcontentloaded')
        page.set_default_timeout(2500)
        page.locator('[data-ref="code"]').fill('123456789')
        page.locator('[data-ref="scan"]').click()
        page.wait_for_timeout(200)
        page.locator('[data-ref="btnMain"]').click()
        page.locator('[data-ref="raidBtn"]').click()
        page.wait_for_timeout(250)
        callback(page)
        if errors: raise AssertionError(f'{label}: browser errors {errors}')
        print(label, 'PASS')
        browser.close()

# Carson solo is the first/best row and selected when it is the only playable attempt.
r=blank()
for n in ['Captain Carson Teva','R5-D4','Colonel Ward','Rotta the Hutt']:
    r[n]=unit(n,2)
def carson(page):
    page.locator('.altbtn[data-alt="carson"]').click()
    page.wait_for_timeout(100)
    first=page.locator('[data-ref="altPanel"] .ar').first.inner_text()
    assert 'Solo Rotta the Hutt (TIER 0 ONLY)' in first and '1ST · BEST' in first, first
run_browser('Carson solo remains first/best',r,carson)

# User can open the low-tier category, pick a comp whose hunters are G13 but not yet R1, and get a red zero-point box.
r=blank()
for n in ['IG-90','Asajj Ventress (Dark Disciple)','Jaxxon']:
    r[n]=unit(n,6)
r['4-LOM']={'name':'4-LOM','owned':True,'stars':7,'gear':13,'relic':0,'icons':[]}; r['Zuckuss']={'name':'Zuckuss','owned':True,'stars':7,'gear':13,'relic':0,'icons':[]}
def unready(page):
    page.locator('.altbtn[data-alt="bh"]').click()
    page.wait_for_timeout(100)
    group=page.locator('.ar-group')
    assert group.count()==1, 'low-tier category is missing'
    assert not group.evaluate('(el) => el.open'), 'category should be collapsed by default'
    assert 'The first team listed is the easiest squad to score with.' in page.locator('[data-ref="altPanel"]').inner_text()
    assert 'they cannot score above Tier 1' in page.locator('[data-ref="altPanel"]').inner_text()
    group.locator('summary').click()
    row=page.locator('[data-pick="2"]')
    assert 'Unavailable' in row.inner_text(), row.inner_text()
    row.click()
    page.wait_for_timeout(100)
    card=page.locator('[data-ref="raidBox"] .team').filter(has_text='IG lead · 4-LOM + Zuckuss')
    assert card.count()==1, 'selected low-tier preview did not replace current team card'
    assert 'team no' in card.get_attribute('class'), card.get_attribute('class')
    assert 'Maximum points: 0' in card.inner_text(), card.inner_text()
    assert card.locator('.pts').inner_text().strip() == '0', card.locator('.pts').inner_text()
    assert page.locator('.ar-group').evaluate('(el) => el.open'), 'selected specialist category should remain expanded'
run_browser('Unavailable alternative remains selectable and renders red/0',r,unready)

# A lower-scoring selected alternative flashes, while the better one is also pulsed as the recommendation.
r=blank()
for n in ['IG-90','Asajj Ventress (Dark Disciple)','4-LOM','Zuckuss','Jaxxon']:
    r[n]=unit(n,6)
def flash(page):
    page.locator('.altbtn[data-alt="bh"]').click()
    page.wait_for_timeout(100)
    assert page.locator('[data-pick="0"]').count()==1
    page.locator('[data-pick="1"]').click()
    page.wait_for_timeout(100)
    assert 'suboptimal' in page.locator('[data-pick="1"]').get_attribute('class'), page.locator('[data-pick="1"]').get_attribute('class')
    assert 'recommended' in page.locator('[data-pick="0"]').get_attribute('class'), page.locator('[data-pick="0"]').get_attribute('class')
run_browser('Non-best alternative flashes and better alternative is highlighted',r,flash)

# Hunters specialist allows any two uncommitted Tier 0 units as fillers; only the BH pair needs relics.
r=blank()
r['IG-90']=unit('IG-90',0)
r['4-LOM']=unit('4-LOM',2); r['Zuckuss']=unit('Zuckuss',2)
r['Captain Carson Teva']=unit('Captain Carson Teva',0); r['Colonel Ward']=unit('Colonel Ward',0)
def hunters_any(page):
    page.locator('.altbtn[data-alt=\"bh\"]').click()
    page.wait_for_timeout(100)
    group=page.locator('.ar-group')
    if not group.evaluate('(el) => el.open'):
        group.locator('summary').click()
    row=page.locator('[data-pick=\"2\"]')
    assert 'Tier 1' in row.inner_text(), row.inner_text()
    assert '450,000' in row.inner_text(), row.inner_text()
    assert 'UNAVAILABLE' not in row.inner_text(), row.inner_text()
    row.click()
    page.wait_for_timeout(100)
    card=page.locator('[data-ref="raidBox"] .team').filter(has_text='IG lead · 4-LOM + Zuckuss')
    assert card.count()==1 and 'team ok' in card.get_attribute('class'), card.get_attribute('class')
    assert card.locator('.pts').inner_text().strip() == '450,000', card.locator('.pts').inner_text()
run_browser('Hunters 3-man only requires relic BH pair plus any two spares',r,hunters_any)

# Tier 0-1 specialists are always in the collapsible section, even when the full team is the default.
r=blank()
for n in ['Major Partagaz','Dedra Meero','KX Security Droid','Stormtrooper (Concept)','Maul (Hate-Fueled)']:
    r[n]=unit(n,2)
def isb_category(page):
    page.locator('.altbtn[data-alt="isb"]').click()
    page.wait_for_timeout(100)
    group=page.locator('.ar-group')
    assert group.count()==1
    assert 'TIER 0–1 SPECIALIST TEAMS' in group.inner_text()
    assert not group.evaluate('(el) => el.open')
    assert group.locator('[data-pick="3"]').count()==1
run_browser('ISB specialist is present below the full teams, collapsed',r,isb_category)

# The collapsed Hunters specialist section always includes separate Tier 0 solos for both hunters.
r=blank()
for n in ['IG-90','Asajj Ventress (Dark Disciple)','4-LOM','Zuckuss','Jaxxon']:
    r[n]=unit(n,6)
for n in ['Major Partagaz','Dedra Meero','KX Security Droid','Stormtrooper (Concept)','Snowtrooper Commander','Stormtrooper Luke','Vel Sartha','Cinta Kaz','Starkiller (Luke Concept)']:
    r[n]=unit(n,0)
def hunter_solos(page):
    page.locator('.altbtn[data-alt="bh"]').click()
    group=page.locator('.ar-group')
    assert group.count()==1 and not group.evaluate('(el) => el.open')
    labels=group.locator('.ar').evaluate_all('(els) => els.map(el => el.title)')
    assert 'Solo 4-LOM (TIER 0 ONLY)' in labels and 'Solo Zuckuss + friends (TIER 0 ONLY)' in labels, labels
    solo4=group.locator('.ar[title="Solo 4-LOM (TIER 0 ONLY)"]')
    soloZ=group.locator('.ar[title="Solo Zuckuss + friends (TIER 0 ONLY)"]')
    assert 'Tier 0' in solo4.evaluate('(el) => el.textContent'), solo4.evaluate('(el) => el.textContent')
    assert 'Tier 0' in soloZ.evaluate('(el) => el.textContent'), soloZ.evaluate('(el) => el.textContent')
    group.locator('summary').click()
    soloZ.click()
    card=page.locator('[data-ref="raidBox"] .team').filter(has_text='Solo Zuckuss + friends (TIER 0 ONLY)')
    assert card.count()==1 and 'team ok' in card.get_attribute('class'), card.get_attribute('class')
    assert card.locator('.crew .m').count()==5, 'Zuckuss solo must show four spare filler units'
run_browser('Hunters Tier 0 solos always shown with fillers',r,hunter_solos)

# Solo 4-LOM remains selectable even when not Gear 13 and previews as unavailable/zero.
r=blank()
for n in ['IG-90','Asajj Ventress (Dark Disciple)','4-LOM','Zuckuss','Jaxxon']:
    r[n]=unit(n,6)
r['4-LOM']=unit('4-LOM',1)
def solo4_unavailable(page):
    page.locator('.altbtn[data-alt="bh"]').click()
    group=page.locator('.ar-group')
    group.locator('summary').click()
    row=group.locator('.ar[title="Solo 4-LOM (TIER 0 ONLY)"]')
    assert 'Unavailable' in row.inner_text(), row.inner_text()
    row.click()
    card=page.locator('[data-ref="raidBox"] .team').filter(has_text='Solo 4-LOM')
    assert card.count()==1 and 'team no' in card.get_attribute('class'), card.get_attribute('class')
    assert 'Maximum points: 0' in card.inner_text(), card.inner_text()
    assert card.locator('.pts').inner_text().strip()=='0'
run_browser('Unavailable Solo 4-LOM previews red and zero',r,solo4_unavailable)

# Vader is always listed in the Sith Tier 0–1 specialist category and is explicitly Tier 0 only.
r=blank()
for n in ['Darth Jar Jar','The Ronin','Yoda (Dark Side Vision)',"Darth Vader (Duel's End)",'Inquisitor Barriss']:
    r[n]=unit(n,6)
def vader_specialist(page):
    page.locator('.altbtn[data-alt="sith"]').click()
    group=page.locator('.ar-group')
    assert group.count()==1 and not group.evaluate('(el) => el.open')
    row=group.locator('.ar').filter(has_text="Solo Darth Vader (Duel's End) (TIER 0 ONLY)")
    assert row.count()==1, group.inner_text()
    group.locator('summary').click()
    row.click()
    page.wait_for_timeout(100)
    card=page.locator('[data-ref="raidBox"] .team').filter(has_text="Solo Darth Vader (Duel's End) (TIER 0 ONLY)")
    assert card.count()==1 and 'team ok' in card.get_attribute('class'), card.get_attribute('class')
    assert card.locator('.pts').inner_text().strip() == '300,000'
run_browser('Vader remains selectable in Tier 0–1 specialists',r,vader_specialist)


# ISB has one five-man Tier 1 specialist (three core plus two free G12+ fillers),
# while the original undersized three-man lineup is capped at Tier 0.
r=blank()
for n in ['Major Partagaz','Dedra Meero','KX Security Droid','Stormtrooper (Concept)','Maul (Hate-Fueled)']:
    r[n]=unit(n,1)
def isb_partagaz_tier1(page):
    page.locator('.altbtn[data-alt="isb"]').click()
    page.wait_for_timeout(100)
    group=page.locator('.ar-group')
    assert group.count()==1 and not group.evaluate('(el) => el.open')
    group.locator('summary').click()
    rows=group.locator('.ar')
    assert rows.count()==2, rows.count()
    tier1=rows.nth(0)
    tier0=rows.nth(1)
    assert 'Partagaz · Dedra · KX + 2 random fillers (TIER 0–1 ONLY)' in tier1.get_attribute('title'), tier1.get_attribute('title')
    assert 'Tier 1 · 450,000' in tier1.inner_text(), tier1.inner_text()
    assert 'Stormtrooper (Concept)' in tier1.inner_text() and 'Maul (Hate-Fueled)' in tier1.inner_text(), tier1.inner_text()
    assert 'Partagaz · Dedra · KX (TIER 0 ONLY)' in tier0.get_attribute('title'), tier0.get_attribute('title')
    assert 'Tier 0 · 300,000' in tier0.inner_text(), tier0.inner_text()
    tier1.click()
    page.wait_for_timeout(100)
    card=page.locator('[data-ref="raidBox"] .team').filter(has_text='Partagaz · Dedra · KX + 2 random fillers')
    assert card.count()==1 and 'team ok' in card.get_attribute('class'), card.get_attribute('class')
    assert card.locator('.pts').inner_text().strip()=='450,000', card.locator('.pts').inner_text()
    group=page.locator('[data-ref="altPanel"] .ar-group')
    tier0=group.locator('.ar[title="Partagaz · Dedra · KX (TIER 0 ONLY)"]')
    tier0.click()
    page.wait_for_timeout(100)
    card=page.locator('[data-ref="raidBox"] .team').filter(has_text='Partagaz · Dedra · KX (TIER 0 ONLY)')
    assert card.count()==1 and 'team ok' in card.get_attribute('class'), card.get_attribute('class')
    assert card.locator('.pts').inner_text().strip()=='300,000', card.locator('.pts').inner_text()
run_browser('ISB full Partagaz lineup reaches Tier 1; undersized lineup is Tier 0 only',r,isb_partagaz_tier1)

# If only the three core units are Gear 12 and every possible spare is below Gear 12,
# the five-man Tier 1 option must remain selectable but unavailable; the 3-man Tier 0 remains valid.
r=blank()
for n in ['Major Partagaz','Dedra Meero','KX Security Droid']:
    r[n]=unit(n,1)
for n in ['Stormtrooper (Concept)','Maul (Hate-Fueled)']:
    r[n]=unit(n,0)
def isb_partagaz_fillers_unready(page):
    page.locator('.altbtn[data-alt="isb"]').click()
    group=page.locator('.ar-group')
    group.locator('summary').click()
    rows=group.locator('.ar')
    assert rows.count()==2
    tier1=rows.nth(0)
    assert 'Unavailable' in tier1.inner_text(), tier1.inner_text()
    assert '0 pts' in tier1.inner_text(), tier1.inner_text()
    tier1.click()
    page.wait_for_timeout(100)
    card=page.locator('[data-ref="raidBox"] .team').filter(has_text='Partagaz · Dedra · KX + 2 random fillers')
    assert card.count()==1 and 'team no' in card.get_attribute('class'), card.get_attribute('class')
    assert 'Maximum points: 0' in card.inner_text(), card.inner_text()
    assert card.locator('.pts').inner_text().strip()=='0'
run_browser('ISB Tier 1 lineup needs two available Gear 12+ fillers',r,isb_partagaz_fillers_unready)

# Alternative panel rises and sinks; rapid reopen cancels the pending close cleanly.
r=blank()
for n in ['Darth Jar Jar','The Ronin','Yoda (Dark Side Vision)', "Darth Vader (Duel's End)",'Inquisitor Barriss',
          'IG-90','Asajj Ventress (Dark Disciple)','4-LOM','Zuckuss','Jaxxon']:
    r[n]=unit(n,6)
def panel_motion(page):
    p=page.locator('[data-ref="altPanel"]')
    page.locator('.altbtn[data-alt="sith"]').click()
    assert not p.evaluate('(el) => el.hidden')
    assert 'is-opening' in p.get_attribute('class'), p.get_attribute('class')
    assert p.evaluate('(el) => getComputedStyle(el).animationName') == 'altPanelRise'
    assert p.locator('.ar-entry').first.evaluate('(el) => getComputedStyle(el).animationName') == 'altTeamRise'
    page.wait_for_timeout(700)
    assert 'is-opening' not in p.get_attribute('class'), p.get_attribute('class')
    page.locator('[data-alt-x]').click()
    assert 'is-closing' in p.get_attribute('class'), p.get_attribute('class')
    assert not p.evaluate('(el) => el.hidden'), 'panel was hidden before exit animation'
    page.wait_for_timeout(60)
    page.locator('.altbtn[data-alt="sith"]').click()
    assert not p.evaluate('(el) => el.hidden')
    assert 'is-opening' in p.get_attribute('class'), p.get_attribute('class')
    assert 'is-closing' not in p.get_attribute('class'), p.get_attribute('class')
    page.wait_for_timeout(750)
    assert not p.evaluate('(el) => el.hidden')
    page.keyboard.press('Escape')
    assert 'is-closing' in p.get_attribute('class')
    page.wait_for_timeout(400)
    assert p.evaluate('(el) => el.hidden'), 'panel did not hide after exit animation'
    assert 'alt-open' not in page.locator('#mount').get_attribute('class')
run_browser('Alternative panel animates in/out and survives rapid reopen',r,panel_motion)

# Reduced-motion preference disables the entrance motion and still closes the panel.
r=blank()
for n in ['Darth Jar Jar','The Ronin','Yoda (Dark Side Vision)', "Darth Vader (Duel's End)",'Inquisitor Barriss']:
    r[n]=unit(n,6)
def reduced_motion_panel(page):
    page.emulate_media(reduced_motion='reduce')
    p=page.locator('[data-ref="altPanel"]')
    page.locator('.altbtn[data-alt="sith"]').click()
    assert not p.evaluate('(el) => el.hidden')
    assert 'is-opening' not in p.get_attribute('class')
    assert p.evaluate('(el) => getComputedStyle(el).animationName') == 'none'
    page.locator('[data-alt-x]').click()
    page.wait_for_timeout(30)
    assert p.evaluate('(el) => el.hidden')
run_browser('Reduced-motion preference disables panel animation',r,reduced_motion_panel)
