import django_filters

from .models import MusicEvent, BlogPost


class MusicEventFilter(django_filters.FilterSet):
    starts_after = django_filters.IsoDateTimeFilter(
        field_name="starts_at",
        lookup_expr="gte",
    )
    starts_before = django_filters.IsoDateTimeFilter(
        field_name="starts_at",
        lookup_expr="lte",
    )
    min_price = django_filters.NumberFilter(
        field_name="price_amount",
        lookup_expr="gte",
    )
    max_price = django_filters.NumberFilter(
        field_name="price_amount",
        lookup_expr="lte",
    )

    class Meta:
        model = MusicEvent
        fields = [
            "status",
            "city",
            "genre",
            "currency",
        ]
        
        

class BlogPostFilter(django_filters.FilterSet):
    category = django_filters.NumberFilter(field_name="category_id")
    author = django_filters.NumberFilter(field_name="author_id")
    tag = django_filters.NumberFilter(method="filter_tag")
    published_after = django_filters.IsoDateTimeFilter(
        field_name="published_at",
        lookup_expr="gte",
    )
    published_before = django_filters.IsoDateTimeFilter(
        field_name="published_at",
        lookup_expr="lte",
    )

    class Meta:
        model = BlogPost
        fields = [
            "status",
            "is_highlight",
            "is_trending",
        ]

    def filter_tag(self, queryset, name, value):
        return queryset.filter(tags__id=value).distinct()

        