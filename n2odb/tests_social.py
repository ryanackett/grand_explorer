"""Link previews (LinkedIn, Facebook, Slack, X)."""
from django.test import TestCase
from django.urls import reverse


class SocialPreviewTests(TestCase):
    def test_home_page_has_an_absolute_preview_image(self):
        self.assertRegex(
            self.client.get(reverse('home')).content.decode(),
            r'property="og:image" content="https://www\.grandexplorer\.org/static/images/social-card[^"]*\.png"',
        )
