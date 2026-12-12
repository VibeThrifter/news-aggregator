-- Story 14.55: a picture per item of the atlas (the link of its first Dutch article's image; only
-- the link, like articles.image_url). Kept with the light archive, so old news has its picture too.
alter table event_atlas add column if not exists image_url text;
