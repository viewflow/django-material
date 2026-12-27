from django.db import models


class Book(models.Model):
    title = models.CharField(max_length=150)

    def __str__(self):
        return self.title


class Chapter(models.Model):
    book = models.ForeignKey(Book, related_name="chapters", on_delete=models.CASCADE)
    title = models.CharField(max_length=150)

    class Meta:
        order_with_respect_to = "book"

    def __str__(self):
        return self.title
