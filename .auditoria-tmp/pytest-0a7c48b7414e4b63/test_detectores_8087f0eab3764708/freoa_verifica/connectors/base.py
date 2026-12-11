ENTRADAS_DE_REDE = ('fetch', 'search', 'resolve', 'health')
class Connector:
    def __init_subclass__(cls):
        sob_guarda(cls)
