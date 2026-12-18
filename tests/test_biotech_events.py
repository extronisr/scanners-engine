import generate as g

LEX=g.scan_utils.build_bt_lexicon({'LLY':'Eli Lilly', 'XENE':'Xenon Pharmaceuticals'})

def item(t, i, **opts):
    return g._bt_item({'title':t,'link':f'https://news.example/{i}',
                       **{'pub_ts':1800000000-i*100},'source':f'Publisher {i}',**opts},LEX)

def cluster(*items):
    return g.scan_utils.cluster_breakthroughs(items)

def test_novo_dupes_group_and_lilly_does_not_take_ticker():
    raw = [item('Novo gets US approval for next-gen obesity drug in race with Lilly', 1),
           item("Novo's Next-Generation Obesity Drug Glemway Wins FDA Approval", 2),
           item('FDA approves combination GLP-1 drug, offering a new option for weight loss', 3),
           item("FDA approves Novo's next-generation obesity injection, Glemway", 4),
           item('Ozempic Maker Novo Nordisk Wins FDA Approval for Brand New Weight Loss Drug', 5),
           item('FDA approves Lilly’s drug Emgality for another indication', 6)]
    assert raw[0]['owner'] == 'NVO'
    assert raw[2]['owner'] == ''
    rows=cluster(*raw)
    assert len(rows)==2
    novo=next(c for c in rows if c['tickers']==['NVO'])
    assert len(novo['sources'])==5
    assert all('LLY' not in a['owner'] for a in novo['articles'])
    assert 'Glemway' in novo['title']
    assert not novo['official']

def test_trial_decision_not_marketing_approval():
    assert item("Alphamab Oncology's ADC JSKN022 Wins FDA Approval for U.S. Clinical Trial Application",1)['cat']=='trial_auth'
    assert item('Alpha Tau Receives FDA Approval to Initiate First Clinical Trial',2)['cat']=='trial_auth'
    assert item('Alpha Tau submits IND application for a Phase 2 trial',3)['cat']=='trial_filing'
    assert item('Novo wins FDA approval for obesity drug after Phase 3 trial',4)['cat']=='fda'
    assert item('EyePoint Cuts 59% Staff Ahead of DURAVYU Phase 3',5) is None
    assert item('FDA Approves Multi-Cancer Blood Test',6)['cat']=='device'

def test_separate_products_and_distinct_trials_do_not_merge():
    rows=cluster(item('FDA approves Wegovy for obesity',1),item('FDA approves Glemway for obesity',2),
                 item('Xenon reports positive Phase 3 results for azetukalner',3,nct='NCT12345678',phases=['PHASE3']),
                 item('Xenon reports positive Phase 3 results for azetukalner',4,nct='NCT87654321',phases=['PHASE3']))
    assert len(rows)==4

def test_stale_cache_reclassified_and_verified_source_first():
    legacy=[{'title':'Novo gets US approval for next-gen obesity drug in race with Lilly',
             'pub_ts':1800000000,'link':'https://example.test/reuters','tickers':['LLY'],
             'sources':[{'link':'https://example.test/reuters','source':'Reuters'}]}]
    raw=list(g._bt_cache_items_for_merge(legacy,1799900000))[0]
    official=item('FDA approves Glemway (Novo Nordisk)',3,asset='Glemway',sponsor='Novo Nordisk',
                  feed='FDA · openFDA',official_market_approval=True)
    assert not official['official']  # domain and source provenance must agree
    official=g._bt_item({**official,'link':'https://api.fda.gov/drug/'},LEX)
    row=cluster(g._bt_item(raw,LEX),official)[0]
    assert row['tickers']==['NVO'] and row['official']
    assert row['sources'][0]['link']=='https://api.fda.gov/drug/'



def test_named_fda_confirmation_does_not_transfer_to_same_ticker_other_product():
    references=[g._bt_item(r,LEX) for r in g._bt_reference_items(1797000000)]
    rows=cluster(*references)
    assert len(rows)==1 and rows[0]['tickers']==['NVO'] and rows[0]['official']
    assert len(rows[0]['sources'])==4
    assert g.fda_gov_source_for('NVO',{'items':rows},'FDA approves Glemway for weight loss')
    assert not g.fda_gov_source_for('NVO',{'items':rows},'FDA approves Wegovy for obesity')
    assert not g._bt_reference_items(1810000000)



def test_live_novo_sponsor_in_post_verb_headline_and_description_bridges_to_same_event():
    official=[g._bt_item(r,LEX) for r in g._bt_reference_items(1797000000)][0]
    titles=['FDA approves new weekly weight loss drug produced by Novo Nordisk',
            'FDA approves new combination weight loss drug from Novo Nordisk']
    matches=[item(t,i,pub_ts=official['pub_ts']+86400) for i,t in enumerate(titles,1)]
    assert all(x['owner']=='NVO' for x in matches)
    assert len(cluster(official,*matches))==1
    assert len(cluster(official,*matches,item("FDA approves Lilly's new weekly weight loss drug",7,pub_ts=official['pub_ts']+86400)))==2
    assert len(cluster(official,*matches,item("FDA approves Novo's Wegovy for obesity",8,pub_ts=official['pub_ts']+86400)))==2


def test_clipped_headline_does_not_guess_unidentified_approval():
    assert item('FDA approves new weight loss drug',1) is None
    assert item('FDA approves new obesity drug',2) is None
    assert item('FDA approves new weekly weight loss drug produced by Novo Nordisk',3)
    assert item('FDA approves Wegovy for obesity',4)
