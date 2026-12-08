"""The analysis (station S3). Read only: nothing in here writes to the database.

verdict.overview      /api/overview    is it the category or the owner's streams
category.trends       /api/category    weekly series of the stand-ins for category demand
market.market         /api/market      all Yu-Gi-Oh sellers together (Weftify snapshots)
plan.plan             /api/plan        best times to sell: all sellers, the owner as one of them
seasons.seasons       /api/seasons     best months, seasons and the record of every year
me.streams            /api/me          every show next to 'your usual' and the category estimate
besttimes.heatmap     /api/besttimes   weekday x hour map
products.summary      /api/products    rising / falling products, best sellers, coming releases
forecast.forecast     (in /api/future) 2-4 week forecast with a range
future.future         /api/future      calendar + forecast
live.view             /api/live        the owner's live show against the usual at this point
export.table          /api/export/<name>.csv

Helpers: stats (median, MAD, modified z-score, percentiles, shrinkage), shows (the owner's shows, outliers,
'your usual'), common (the result envelope, weeks, plain-words formatting).
"""
