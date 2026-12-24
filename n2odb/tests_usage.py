"""Usage tracking: GoatCounter tag, and staff/bot marks on UserAction."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import UserAction
from .utils import _log_user_action

BROWSER = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36'


class UsageTrackingTests(TestCase):
    def setUp(self):
        self.staff = get_user_model().objects.create_user(
            'curator', email='curator@example.com', password='x', is_staff=True)

    def log(self, user_agent, user=None):
        request = RequestFactory().post('/get-data/', HTTP_USER_AGENT=user_agent)
        request.session = SessionStore()
        request.user = user or AnonymousUser()
        _log_user_action(request, 'EXPLORE', payload={})
        action = UserAction.objects.latest('pk')
        return action.is_bot, action.is_staff

    def test_marks_bots_and_staff(self):
        self.assertEqual(self.log(BROWSER), (False, False))
        self.assertEqual(self.log(BROWSER, self.staff), (False, True))
        for ua in ('', 'curl/8.5.0', 'python-requests/2.32',
                   'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)',
                   BROWSER.replace('Chrome', 'HeadlessChrome')):
            self.assertEqual(self.log(ua), (True, False), ua)

    def test_visitor_counter_is_left_out_for_staff(self):
        self.assertContains(self.client.get(reverse('home')), 'ryanackett.goatcounter.com')
        self.client.force_login(self.staff)
        self.assertNotContains(self.client.get(reverse('home')), 'goatcounter')


class UsageAdminTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser(
            'boss', email='boss@example.com', password='x'))
        self.url = reverse('admin:n2odb_useraction_changelist')

    def add(self, session, action='EXPLORE', count=5, **kwargs):
        return UserAction.objects.create(
            session_key=session, action_type=action, result_count=count, **kwargs)

    def test_summary_counts_sessions_and_leaves_out_staff_and_bots(self):
        corn = {'crops': ['Corn'], 'years': [1, 5]}
        self.add('a', filters=corn)
        self.add('a', filters=corn)                          # same person again: counts once
        self.add('b', filters={'crops': ['Rice']}, count=0)
        self.add('b', 'DOWNLOAD_CART', 3, download_ids=[999999])   # a treatment since removed
        self.add('s', filters=corn, is_staff=True)
        self.add('x', filters=corn, is_bot=True)
        usage = self.client.get(self.url).context['usage']
        self.assertEqual(dict(usage['tiles'])['Sessions'], 2)
        self.assertEqual([(b['label'], b['n']) for b in usage['values'][0]['bars']], [('Corn', 1), ('Rice', 1)])
        self.assertEqual([s['pct'] for s in usage['steps']], [100, 100, 50, 50])
        self.assertEqual([b['label'] for b in usage['empty']], ['Crop: Rice'])
        everyone = self.client.get(self.url, {'who': 'all'}).context['usage']
        self.assertEqual(dict(everyone['tiles'])['Sessions'], 4)

    def test_survives_junk_posted_as_filters_and_an_empty_log(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)
        for junk in ([], 'x', {'crops': 'Corn', 'soil': [{'a': 1}, None], 'years': ['x']},
                     {'crops': ['<script>alert(1)</script>']}):
            self.add('a', filters=junk)
        self.assertNotContains(self.client.get(self.url), '<script>alert(1)')

    def test_is_read_only(self):
        action = self.add('a')
        self.assertEqual(self.client.get(reverse('admin:n2odb_useraction_add')).status_code, 403)
        self.assertEqual(self.client.post(
            reverse('admin:n2odb_useraction_delete', args=[action.pk]), {'post': 'yes'}).status_code, 403)

    def test_homepage_shows_the_summary_only_to_staff_who_may_view_the_log(self):
        self.add('a')
        old = self.add('b')
        UserAction.objects.filter(pk=old.pk).update(timestamp=timezone.now() - timedelta(days=90))
        home = reverse('admin:index')
        for query, sessions in (({}, 1), ({'period': 'all'}, 2), ({'period': 'junk'}, 1)):
            response = self.client.get(home, query)
            self.assertEqual(dict(response.context['usage']['tiles'])['Sessions'], sessions)
            self.assertContains(response, 'usage-chart')
        points = self.client.get(home, {'period': 'all'}).context['usage']['timeline']['points']
        self.assertEqual((sum(p['sessions'] for p in points), points[-1]['sessions']), (2, 1))
        self.client.force_login(get_user_model().objects.create_user(
            'helper', email='helper@example.com', password='x', is_staff=True))
        self.assertNotContains(self.client.get(home), 'usage-chart')

    def test_graph_covers_the_whole_period_even_before_the_first_action(self):
        self.add('a')
        start = timezone.now() - timedelta(days=7)
        for url, query, points in ((reverse('admin:index'), {'period': '30'}, 31),
                                   (reverse('admin:index'), {'period': '7'}, 8),
                                   (self.url, {'timestamp__gte': str(start)}, 8),
                                   (self.url, {}, 1)):
            timeline = self.client.get(url, query).context['usage']['timeline']
            self.assertEqual((timeline['unit'], len(timeline['points'])), ('day', points), query)
