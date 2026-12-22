from django.urls import path

from voting import views

app_name = "voting"
urlpatterns = [
    path("", views.assemblies_view, name="assemblies"),
    path("<int:assembly_id>", views.assembly_detail_view, name="assembly_detail"),
    path("<int:assembly_id>/content", views.assembly_content_view, name="assembly_content"),
    path("<int:assembly_id>/attend", views.confirm_attendance_view, name="confirm_attendance"),
    path("ballot/<int:voting_id>", views.cast_ballot_view, name="cast_ballot"),
]
