class X(Connector):
    def fetch(self, c):
        return connector_fetch(c)
    def _lista(self):
        return connector_fetch('u')
