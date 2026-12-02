"""Reviewed destinations for the shallow income taxonomy."""

TAXONOMY = {
    'paid-work': ('Paid Work', {
        'remote-employment': 'Remote Employment',
        'freelancing-and-contracts': 'Freelancing & Contracts',
        'direct-business-opportunities': 'Direct Business Opportunities',
    }),
    'audience-and-content': ('Audience & Content', {
        'social-media-and-video': 'Social Media & Video',
        'websites-and-publications': 'Websites & Publications',
        'virtual-creators': 'Virtual Creators',
    }),
    'functional-products': ('Functional Products', {
        'software-and-applications': 'Software & Applications',
        'digital-products-and-assets': 'Digital Products & Assets',
        'physical-products': 'Physical Products',
    }),
    'creative-products': ('Creative Products', {
        'games-and-interactive-entertainment': 'Games & Interactive Entertainment',
        'books-and-stories': 'Books & Stories',
        'art-audio-and-entertainment': 'Art, Audio & Entertainment',
    }),
    'investing': ('Investing', {
        'stocks-and-funds': 'Stocks & Funds',
        'savings-and-fixed-income': 'Savings & Fixed Income',
        'real-estate-and-alternative-investments': 'Real Estate & Alternative Investments',
    }),
    'other-income': ('Other Income', {
        'bounties-and-competitions': 'Bounties & Competitions',
        'rewards-and-paid-participation': 'Rewards & Paid Participation',
        'other-opportunities': 'Other Opportunities',
    }),
}

# Every known second-level legacy branch has an explicit destination. Deeper
# paths inherit it unless they distinguish a different type of income.
LEGACY_BRANCHES = {
    'services': ('paid-work', {
        'ai-assisted-freelancing': 'freelancing-and-contracts',
        'productized-services': 'freelancing-and-contracts',
        'business-automation-services': 'direct-business-opportunities',
        'lead-generation-services': 'direct-business-opportunities',
        'research-and-data-services': 'direct-business-opportunities',
    }),
    'digital-content': ('audience-and-content', {
        'blogs-newsletters-and-websites': 'websites-and-publications',
        'online-content-and-media': 'websites-and-publications',
        'instagram-and-social-accounts': 'social-media-and-video',
        'tiktok-and-short-form-video': 'social-media-and-video',
        'original-images-video-and-entertainment': 'social-media-and-video',
        'virtual-creators-and-ai-influencers': 'virtual-creators',
        'youtube-channels': 'social-media-and-video',
    }),
    'digital-products': ('functional-products', {
        'software-apps-and-extensions': 'software-and-applications',
        'game-development-marketplaces': 'software-and-applications',
        'automation-products-and-templates': 'digital-products-and-assets',
        'data-products-and-apis': 'software-and-applications',
        'digital-art-models-and-assets': 'digital-products-and-assets',
        'licensing-and-royalties': 'digital-products-and-assets',
        'games-and-interactive-products': 'creative-products/games-and-interactive-entertainment',
        'books-and-ebooks': 'creative-products/books-and-stories',
    }),
    'ecommerce': ('functional-products', dict.fromkeys(
        ('dropshipping', 'online-reselling', 'print-on-demand', 'specialized-physical-products'),
        'physical-products')),
    'investing': ('investing', {
        'stocks-and-etfs': 'stocks-and-funds',
        'bonds-gics-and-income-assets': 'savings-and-fixed-income',
        'real-estate-and-reits': 'real-estate-and-alternative-investments',
        'alternative-and-collectible-assets': 'real-estate-and-alternative-investments',
    }),
    'alternative-income': ('other-income', {
        **dict.fromkeys(('creative-competitions', 'open-source-bounties', 'programming-competitions',
                         'research-competitions', 'software-bug-bounties'), 'bounties-and-competitions'),
        'referral-and-reward-programs': 'rewards-and-paid-participation',
        'asset-rental': 'paid-work/direct-business-opportunities',
    }),
}

OVERRIDES = {
    'digital-products/digital-art-models-and-assets/original-audio-and-sound-libraries':
        'creative-products/art-audio-and-entertainment',
}

# A usable existing ID is retained for each of these consolidated niches.
IDENTITY_SOURCES = {
    'functional-products/software-and-applications': 'digital-products/game-development-marketplaces',
    'creative-products/books-and-stories': 'digital-products/books-and-ebooks',
}


def destination(path):
    parts = path.split('/')
    category = parts[0]
    if path in OVERRIDES:
        return OVERRIDES[path]
    if category in TAXONOMY and (len(parts) == 1 or len(parts) == 2 and parts[1] in TAXONOMY[category][1]):
        return path
    target, branches = LEGACY_BRANCHES[category]
    if len(parts) == 1:
        return target
    branch = branches[parts[1]]
    return branch if '/' in branch else f'{target}/{branch}'
