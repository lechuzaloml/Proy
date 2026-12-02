from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.util import connection as urllib3_connection
from requests.adapters import HTTPAdapter


class _PinnedHTTPConnection(HTTPConnection):
    def __init__(self, *args, pinned_ip, **kwargs):
        self.pinned_ip = pinned_ip
        super().__init__(*args, **kwargs)

    def _new_conn(self):
        return urllib3_connection.create_connection(
            (self.pinned_ip, self.port),
            self.timeout,
            source_address=self.source_address,
            socket_options=self.socket_options,
        )


class _PinnedHTTPSConnection(HTTPSConnection):
    def __init__(self, *args, pinned_ip, **kwargs):
        self.pinned_ip = pinned_ip
        super().__init__(*args, **kwargs)

    def _new_conn(self):
        return urllib3_connection.create_connection(
            (self.pinned_ip, self.port),
            self.timeout,
            source_address=self.source_address,
            socket_options=self.socket_options,
        )


class PinnedIPAdapter(HTTPAdapter):
    def __init__(self, pinned_ip):
        self.pinned_ip = pinned_ip
        super().__init__(max_retries=0)

    def get_connection_with_tls_context(
        self,
        request,
        verify,
        proxies=None,
        cert=None,
    ):
        pool = super().get_connection_with_tls_context(
            request,
            verify,
            proxies,
            cert,
        )
        pool.ConnectionCls = (
            _PinnedHTTPSConnection
            if request.url.lower().startswith("https://")
            else _PinnedHTTPConnection
        )
        pool.conn_kw["pinned_ip"] = self.pinned_ip
        return pool
