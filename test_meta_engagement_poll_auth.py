import unittest

from meta_engagement_poll import _is_meta_auth_error


class MetaEngagementAuthTests(unittest.TestCase):
    def test_expired_oauth_token_is_classified_as_auth_warning(self):
        error = RuntimeError(
            'Meta API 400: {"error":{"message":"Error validating access token: '
            'Session has expired","type":"OAuthException","code":190}}'
        )
        self.assertTrue(_is_meta_auth_error(error))

    def test_other_meta_api_errors_are_not_suppressed(self):
        error = RuntimeError(
            'Meta API 500: {"error":{"message":"Internal server error","code":2}}'
        )
        self.assertFalse(_is_meta_auth_error(error))


if __name__ == "__main__":
    unittest.main()
