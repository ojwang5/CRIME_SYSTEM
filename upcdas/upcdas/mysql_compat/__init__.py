"""
Project-local MySQL/MariaDB backend.

Overrides Django's built-in MySQL backend so that the hard-coded
minimum_database_version check allows MariaDB 10.4 (XAMPP default).

Django 6.x requires MariaDB 10.11+, but this project targets environments
running MariaDB 10.4 (XAMPP). This compatibility shim lowers that threshold
so the project runs unchanged against MariaDB 10.4.
"""
