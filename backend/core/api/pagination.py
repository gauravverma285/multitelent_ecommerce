from rest_framework.pagination import CursorPagination, PageNumberPagination


class DefaultCursorPagination(CursorPagination):
    """Stable, index-friendly pagination for large lists (UUIDv7 ids are time ordered)."""

    page_size = 25
    max_page_size = 100
    page_size_query_param = "page_size"
    ordering = "-created_at"


class SmallPagePagination(PageNumberPagination):
    """For small admin lists that need page numbers."""

    page_size = 25
    max_page_size = 100
    page_size_query_param = "page_size"
