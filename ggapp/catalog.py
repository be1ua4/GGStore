"""Small verified identity index, not an assertion of account ownership.

VK Mail ID: https://help.mail.ru/vkmail/app_ios/app/launch/ (App Store link).
Online ID: original App Store link supplied by the user, confirmed on device.
Only successful authenticated redownload metadata may enter the account list.
"""
from .core import app_id
from .store import Cancelled, StoreError
from .workflow import app_events

KNOWN_APPS = {
    '1563419339': ('VK Почта', ('vk почта', 'вк почта', 'vk mail', 'vkпочта', 'вкпочта')),
    '6742457200': ('Онлайн', ('сбер', 'сбербанк', 'онлайн')),
}

# These are identity records, not IPA files and not proof of a user's license.
ARCHIVE = [
    {'id':'1563419339','name':'VK Почта','aliases':'вк почта vk mail',
     'source':'https://help.mail.ru/vkmail/app_ios/app/launch/'},
    {'id':'6742457200','name':'Онлайн','aliases':'сбер сбербанк assets online',
     'source':'https://apps.apple.com/app/id6742457200'},
    {'id':'6504287215','name':'Happ — Proxy Utility','aliases':'хапп happ vpn proxy',
     'seller':'Flyfrog LLC','source':'https://apps.apple.com/ca/app/happ-proxy-utility/id6504287215'},
    {'id':'6755534634','name':'Альфото — Умная камера','aliases':'альфа банк альфабанк alfabank альфото alfото',
     'publisherLabel':'Приложение Альфа-Банка','source':'https://t.me/AlfaBank/3480'},
    {'id':'6739530834','name':'MAX: общение, звонки, сервисы','aliases':'макс мах max мессенджер messenger',
     'seller':'MAX LLC','source':'https://applecensorship.com/app-store-monitor/app/6739530834'},
    {'id':'6443843135','name':'СберKids (Kids — копи и обучайся)','aliases':'сбер кидс сберкидс sberkids kids детский сбер банк',
     'publisherLabel':'СберKids (архив App Store)','source':'https://apps.apple.com/ru/app/kids-копи-и-обучайся/id6443843135'},
    {'id':'492224193','name':'СберБанк Онлайн (классический)','aliases':'сбер сбербанк онлайн sberbank online банк',
     'publisherLabel':'СберБанк (архив App Store)','source':'https://apps.apple.com/ru/app/id492224193'},
]

FAVORITES = (('6504287215','Happ'),('6742457200','Онлайн'),
             ('6755534634','Альфото'),('6739530834','MAX'))


def favorite_apps():
    indexed={str(app['id']):app for app in ARCHIVE}
    return [dict(indexed[identifier],favoriteLabel=title,_archive=True,_favorite=True,
                 priceKnown=False,_origin='Общее избранное') for identifier,title in FAVORITES]


def with_favorites(records):
    """Decorate real records and fill missing identities without inventing ownership."""
    favorites={str(app['id']):app for app in favorite_apps()}
    rows=[]
    seen=set()
    for record in records:
        app=dict(record)
        key=str(app.get('id',''))
        if key in favorites:
            app['_favorite']=True
            app['aliases']=favorites[key].get('aliases','')+' '+str(app.get('aliases',''))
        rows.append(app)
        seen.add(key)
    for key,app in favorites.items():
        if key not in seen:
            rows.append(dict(app,inPurchases=False,onDevice=False,_catalogOnly=True))
    return rows


def archive_search(query,records=()):
    query=' '.join(query.casefold().split())
    merged={str(app['id']):dict(app,_origin='Карточка каталога') for app in ARCHIVE}
    for app in records:
        if app.get('id'):
            key=str(app['id'])
            # Keep verified aliases, but prefer a device/account's actual app identity.
            merged[key]=dict(merged.get(key,{}),**dict(app,_origin='Из библиотеки или с iPhone'))
    matches=[]
    for app in merged.values():
        text=' '.join(str(app.get(key,'')).casefold() for key in ('name','aliases','bundleID'))
        if query and all(word in text for word in query.split()):
            matches.append(dict(app,_archive=True,priceKnown=False))
    return sorted(matches,key=lambda app:str(app.get('name','')).casefold())


def known_app_id(value):
    query = ' '.join(value.casefold().split())
    for identifier, (_, aliases) in KNOWN_APPS.items():
        if query in aliases:
            return identifier
    return app_id(value)


def complete_catalog(events, store, cancel, progress=lambda text:None):
    event = dict(app_events(events))
    apps = list(event.get('apps') or [])
    present = {str(app['id']) for app in apps}
    checks = {}
    for identifier, (name, _) in KNOWN_APPS.items():
        if identifier in present:
            continue
        if cancel.is_set():
            raise Cancelled('Операция отменена.')
        progress('Проверяем повторную загрузку: '+name+'…')
        try:
            recovered = app_events(store('resolve-owned','--app-id',identifier)).get('apps') or []
            matches = [app for app in recovered if str(app.get('id')) == identifier]
            if matches:
                apps.append(matches[0])
                present.add(identifier)
            else:
                checks[identifier] = 'unconfirmed'
        except StoreError as error:
            if error.code in ('sign_in_required','account_changed','cancelled'):
                raise
            checks[identifier] = error.code
        except Cancelled:
            raise
        except Exception:
            checks[identifier] = 'check_failed'
    event.update(apps=apps, recoveryChecks=checks)
    return [event]
