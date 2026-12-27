import ssl

import requests
import truststore


class SystemHTTPSAdapter(requests.adapters.HTTPAdapter):
    """Use the operating system trust store."""

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        super().init_poolmanager(*args, **kwargs)
