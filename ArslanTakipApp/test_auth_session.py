from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.sessions.backends.db import SessionStore
from django.test import Client, SimpleTestCase, override_settings
from django.urls import resolve

from .api_views import auth_session


@override_settings(
    ALLOWED_HOSTS=['testserver'],
    SECRET_KEY='auth-session-tests-only',
    SESSION_ENGINE='django.contrib.sessions.backends.db',
    SESSION_SAVE_EVERY_REQUEST=False,
    SESSION_COOKIE_NAME='sessionid',
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=True,
    SESSION_COOKIE_SAMESITE='Lax',
)
class AuthSessionTests(SimpleTestCase):
    url = '/api/auth/session/'
    session_key = 'a' * 32

    def setUp(self):
        self.client = Client()
        self.user = User(
            pk=17, username='shipment.user', first_name='Test',
            last_name='User', email='shipment@example.com', is_active=True,
            is_staff=False, is_superuser=False, password='test-password-hash',
        )

    def session_record(self, session_hash=None):
        data = {
            '_auth_user_id': str(self.user.pk),
            '_auth_user_backend': 'django.contrib.auth.backends.ModelBackend',
            '_auth_user_hash': (
                self.user.get_session_auth_hash() if session_hash is None else session_hash
            ),
        }
        return SimpleNamespace(session_data=SessionStore().encode(data))

    def test_url_resolves_to_session_view(self):
        self.assertIs(resolve(self.url).func, auth_session)

    def test_authenticated_user_receives_identity_and_permissions(self):
        self.client.cookies[settings.SESSION_COOKIE_NAME] = self.session_key
        groups = [{'id': 12, 'name': 'Sevkiyat'}]
        permissions = {'ArslanTakipApp.view_sevkiyatplanlama', 'auth.view_user'}
        with (
            patch.object(SessionStore, '_get_session_from_db', return_value=self.session_record()),
            patch('django.contrib.auth.backends.ModelBackend.get_user', return_value=self.user),
            patch.object(User, 'groups', new_callable=PropertyMock) as group_manager,
            patch.object(self.user, 'get_all_permissions', return_value=permissions),
            patch.object(SessionStore, 'save') as save,
        ):
            group_manager.return_value.order_by.return_value.values.return_value = groups
            # Query parameters must not let the caller choose another user.
            response = self.client.get(self.url, {'user_id': 999, 'username': 'someone-else'})

        self.assertEqual(response.status_code, 200)
        self.assertJSONEqual(response.content, {
            'authenticated': True,
            'user': {
                'id': 17, 'username': 'shipment.user', 'first_name': 'Test',
                'last_name': 'User', 'full_name': 'Test User',
                'email': 'shipment@example.com', 'is_active': True,
                'is_staff': False, 'is_superuser': False,
                'groups': groups, 'permissions': sorted(permissions),
            },
        })
        self.assertNotIn(self.session_key.encode(), response.content)
        self.assertNotIn(self.user.password.encode(), response.content)
        save.assert_not_called()
        self.assertNotIn(settings.SESSION_COOKIE_NAME, response.cookies)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('Cookie', response['Vary'])

    def test_anonymous_user_cannot_receive_identity(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 401)
        self.assertJSONEqual(response.content, {'authenticated': False})
        self.assertNotIn(settings.SESSION_COOKIE_NAME, response.cookies)

    def test_expired_or_unknown_session_is_rejected(self):
        self.client.cookies[settings.SESSION_COOKIE_NAME] = self.session_key
        with (
            patch.object(SessionStore, '_get_session_from_db', return_value=None),
            patch('django.contrib.auth.backends.ModelBackend.get_user') as get_user,
        ):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 401)
        self.assertJSONEqual(response.content, {'authenticated': False})
        get_user.assert_not_called()

    def test_inactive_user_is_rejected(self):
        self.user.is_active = False
        self.client.cookies[settings.SESSION_COOKIE_NAME] = self.session_key
        with (
            patch.object(SessionStore, '_get_session_from_db', return_value=self.session_record()),
            patch('django.contrib.auth.backends.ModelBackend.get_user', return_value=self.user),
        ):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 401)
        self.assertJSONEqual(response.content, {'authenticated': False})

    def test_revoked_session_is_rejected(self):
        self.client.cookies[settings.SESSION_COOKIE_NAME] = self.session_key
        with (
            patch.object(SessionStore, '_get_session_from_db', return_value=self.session_record('invalid-auth-hash')),
            patch('django.contrib.auth.backends.ModelBackend.get_user', return_value=self.user),
            patch.object(SessionStore, 'delete') as delete,
        ):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 401)
        self.assertJSONEqual(response.content, {'authenticated': False})
        delete.assert_called_once()

    def test_post_is_not_allowed(self):
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response['Allow'], 'GET')
