-- Schemas are named staging, intermediate, and marts, without dbt's usual prefix.
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ (custom_schema_name or target.schema) | trim }}
{%- endmacro %}
