import unittest
from unittest.mock import patch
# GitHub has the real enrich_verified.py. A minimal injected source-policy double
# permits isolated offline unit tests when the upstream repo is not mounted.
try:
    import enrich_verified
except ModuleNotFoundError:
    import sys, types
    from urllib.parse import urlsplit
    import re
    m=types.ModuleType('enrich_verified')
    def safe_url(u, host=None):
        try:
            p=urlsplit(u)
            h=p.hostname or ''
            return (p.scheme=='https' and bool(re.fullmatch(r'(?:[a-z0-9-]+\.)+[a-z]{2,63}',h))
                    and not p.username and not p.password and not p.port and not p.query and not p.fragment
                    and not any(h==x or h.endswith('.'+x) for x in ('localhost','local','internal','example','test','invalid'))
                    and (host is None or h.removeprefix('www.')==host.removeprefix('www.')))
        except Exception:return False
    m.safe_url=safe_url
    m.request=lambda *a,**kw:(0,b'',a[0])
    m.get_robots=lambda *a,**kw:None
    m.allowed_robots=lambda robots,u:robots is True
    m.same_site_hosts=lambda a,b:a.removeprefix('www.')==b.removeprefix('www.')
    sys.modules['enrich_verified']=m
import website_observations as obs

HTML='''<html><head><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="description" content="Local dentistry"></head><body><a href="/appointments">Book an appointment</a><footer>Copyright © 2026 Example Dental</footer></body></html>'''

class ObservationTests(unittest.TestCase):
    def test_positive_exact_facts(self):
        rows,links=obs.observations_for_page('Dental','https://dentalclinic.com/','https://dentalclinic.com/',HTML,'T')
        d={r['observation']:r for r in rows}
        for k in ('viewport_meta','meta_description','onsite_booking_link','booking_keyword','copyright_year'):
            self.assertEqual(d[k]['result'],'observed',k)
            self.assertEqual(d[k]['page_url'],'https://dentalclinic.com/')
        self.assertIn('https://dentalclinic.com/appointments',d['onsite_booking_link']['evidence'])
    def test_missing_not_claimed_as_site_missing(self):
        rows,_=obs.observations_for_page('Dental','https://dentist.com/','https://dentist.com/','<html><body>Welcome</body></html>','T')
        self.assertTrue(all(x['result']=='not_observed' for x in rows if x['observation'] not in ('https_html_fetched',)))
        self.assertIn('not proof',next(x['interpretation'] for x in rows if x['observation']=='onsite_booking_link'))
    def test_non_https_rejected_before_network(self):
        with patch.object(obs,'request',side_effect=AssertionError('network must not run')):
            v=obs.inspect({'business_name':'x','website':'http://dentist.com'})
        self.assertEqual(v[0]['result'],'unknown')
    def test_private_hostname_rejected_before_network(self):
        with patch.object(obs,'request',side_effect=AssertionError('network must not run')):
            v=obs.inspect({'business_name':'x','website':'https://localhost/'})
        self.assertEqual(v[0]['result'],'unknown')
    def test_robots_unavailable_fails_closed(self):
        with patch.object(obs,'get_robots',return_value=None),patch.object(obs,'request',side_effect=AssertionError('no fetch')):
            v=obs.inspect({'business_name':'x','website':'https://dentist.com/'})
        self.assertEqual(v[0]['result'],'unknown')
    def test_unavailable_http_not_missing_features(self):
        with patch.object(obs,'get_robots',return_value=True),patch.object(obs,'request',return_value=(429,b'','https://dentist.com/')):
            v=obs.inspect({'business_name':'x','website':'https://dentist.com/'})
        self.assertEqual(v[0]['observation'],'inspection')
        self.assertEqual(v[0]['result'],'unknown')
    def test_external_link_not_counted_as_booking(self):
        html='<html><body><a href="https://othersite.com/book">Click here</a></body></html>'
        rows,_=obs.observations_for_page('Dental','https://dentist.com/','https://dentist.com/',html,'T')
        self.assertEqual(next(x['result'] for x in rows if x['observation']=='onsite_booking_link'),'not_observed')
    def test_javascript_link_not_counted(self):
        html='<a href="javascript:alert(1)">Book now</a>'
        rows,_=obs.observations_for_page('Dental','https://dentist.com/','https://dentist.com/',html,'T')
        self.assertEqual(next(x['result'] for x in rows if x['observation']=='onsite_booking_link'),'not_observed')
    def test_copyright_year_not_article_year(self):
        html='<html><body>Our blog from 2019 is popular. © 2026 Dental Co</body></html>'
        rows,_=obs.observations_for_page('Dental','https://dentist.com/','https://dentist.com/',html,'T')
        found=next(x['evidence'] for x in rows if x['observation']=='copyright_year')
        self.assertIn('2026',found)
    def test_no_message_queue_or_smtp_import(self):
        import inspect
        source=inspect.getsource(obs)
        self.assertNotIn('smtplib',source)
        self.assertNotIn('wp_remote_post',source)

if __name__=='__main__':unittest.main()
