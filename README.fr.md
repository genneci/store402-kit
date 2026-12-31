# Store402 Kit

Un outil Python indépendant et sans dépendance de prévalidation des exemples
HTTP x402 v2 hors ligne, utile avant d'intégrer une API payante. Ni portefeuille,
clé d'API, signature, appel réseau, facilitateur ni paiement.
[English documentation](README.md).

L'objectif est la **validation structurelle du challenge HTTP**, pas la
conformité intégrale x402, la vérification cryptographique, l'existence des
actifs ou du réseau, le règlement ou la sûreté financière. Utiliser une capture
locale anonymisée ou un exemple synthétique. Un résultat valide ne donne pas
autorisation de payer. L'outil ne contacte jamais l'URL de la capture.

Spécifications publiques :

- [Structure x402 v2](https://github.com/x402-foundation/x402/blob/main/specs/x402-specification-v2.md)
- [Transport HTTP](https://github.com/x402-foundation/x402/blob/main/specs/transports-v2/http.md)

Code original conçu en référence aux spécifications publiques ; ce n'est ni un
SDK officiel ni un service de certification. Les tests emploient des identifiants
synthétiques et des domaines réservés et excluent toute information de compte
ou service de production.

Voir [SECURITY.md](SECURITY.md), [CONTRIBUTING.md](CONTRIBUTING.md) et
[la licence MIT](LICENSE).

## Démarrage (Python 3.9+)

Aucune dépendance à installer. À la racine du dépôt :

```sh
python3 -m store402_kit demo
python3 -m store402_kit check fixtures/valid.json --json
python3 -m unittest discover -s tests -v
```

Générer un nouvel exemple synthétique avec `python3 -m store402_kit sample`.
`check` lit un fichier JSON régulier local UTF-8 d'au plus 64 Kio, pas une URL.
Code de retour : 0 si structure valide, 1 si constat de validation, 2 si erreur
fichier/CLI. Le rapport JSON contient `valid`, `acceptance_count` et `issues`
(codes, chemins et messages diagnostiques statiques).

## Format de capture

Objet JSON avec `status` entier `402`, `headers` liste de paires `[nom,valeur]`
(préserve les doublons), un unique en-tête `PAYMENT-REQUIRED` insensible à la
casse, encodé en base64 canonique d'un JSON UTF-8 (8 190 octets encodés maximum).

`expected` facultatif est une politique locale : chaînes exactes `scheme`,
`network`, `asset`, `payTo`, et exactement l'un de `amount` ou `max_amount`
comme entier JSON borné non négatif en unités atomiques. Dans l'en-tête x402,
le montant est en revanche une chaîne de chiffres décimaux. Le prix et
l'identité doivent correspondre à la même offre ; une offre à un prix similaire
sur un autre réseau ne suffit pas.

Le JSON décodé nécessite `x402Version: 2`, une ressource avec URL absolue HTTP(S)
sans identifiants, et `accepts` non vide. Le kit vérifie les champs requis et la
syntaxe des identifiants réseau CAIP-2. Il ne couvre que le schéma `exact`,
avec délai maximal entier positif. Taille des montants et profondeur JSON
bornées. Les schémas non couverts sont signalés, les champs facultatifs sont
partiellement contrôlés et les extensions inconnues ne sont pas interprétées.
La syntaxe de l'URL ne prouve ni sûreté, ni accessibilité, ni propriété, ni
validité des adresses et actifs, ni autorisation ou règlement. Les identifiants
synthétiques fournis ne sont pas des adresses de chaîne réelles.

Depuis Python, utiliser `validate_fixture` dans `store402_kit.validate` avec
un dictionnaire local anonymisé. Les limites de taille des fichiers concernent
le CLI ; les appels directs doivent borner eux-mêmes leur entrée. Cette version
ne simule ni vérification du facilitateur, ni middleware, ni CORS navigateur,
ni véritable requête HTTP.

Exemple de rejet : `python3 -m store402_kit check fixtures/invalid-price.json --json`
retourne le code 1, car le prix attendu diffère du challenge synthétique.
