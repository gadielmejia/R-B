from datetime import datetime, timedelta

import jwt

from app.database.database import db
from app.models.audit_event import AuditEvent
from app.models.categoria import Categoria
from app.models.prenda import Prenda
from app.models.prenda_imagen import PrendaImagen
from app.models.reserva import Reserva
from app.models.usuarios import Usuarios


def _admin_headers(app):
    token = jwt.encode(
        {"rol": "admin", "exp": datetime.utcnow() + timedelta(hours=1)},
        app.config["SECRET_KEY"],
        algorithm="HS256",
    )
    return {"Authorization": f"Bearer {token}"}


def test_reporte_trimestral_sin_datos_no_se_descarga(client, app):
    with app.app_context():
        old_date = datetime(2000, 1, 1)
        db.session.query(Usuarios).update({
            Usuarios.created_at: old_date,
            Usuarios.updated_at: old_date,
        })
        db.session.query(AuditEvent).delete()
        db.session.commit()

    response = client.get(
        f"/api/reportes/trimestral/excel?year={datetime.utcnow().year}&quarter=1",
        headers=_admin_headers(app),
    )

    assert response.status_code == 404
    assert "No hay datos para el trimestre" in response.get_json()["message"]


def test_reporte_trimestral_con_eventos_se_descarga(client, app):
    current_year = datetime.utcnow().year
    with app.app_context():
        db.session.add(AuditEvent(
            entity_type="Reserva",
            entity_id="1",
            action="create",
            occurred_at=datetime(current_year, 1, 15),
            changes={"after": {"estado": "Pendiente"}},
        ))
        db.session.commit()

    response = client.get(
        f"/api/reportes/trimestral/excel?year={current_year}&quarter=1",
        headers=_admin_headers(app),
    )

    assert response.status_code == 200
    assert response.mimetype == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def test_reporte_trimestral_solo_catalogo_y_usuarios_no_se_descarga(client, app):
    current_year = datetime.utcnow().year
    with app.app_context():
        db.session.query(AuditEvent).delete()
        category = Categoria(nombre="Categoria de prueba trimestral")
        db.session.add(category)
        db.session.flush()

        product = Prenda(
            idCategoria=category.idCategoria,
            nombre_prenda="Prenda de prueba trimestral",
            precio_alquiler=100,
            created_at=datetime(2000, 1, 1),
            updated_at=datetime(2000, 1, 1),
        )
        db.session.add(product)
        db.session.flush()
        db.session.commit()
        product_id = product.idPrenda

    for quarter, month in ((2, 4), (4, 10)):
        period_date = datetime(current_year, month, 15)
        with app.app_context():
            db.session.query(Usuarios).update({
                Usuarios.created_at: period_date,
                Usuarios.updated_at: period_date,
            })
            db.session.add(PrendaImagen(
                idPrenda=product_id,
                filename=f"prueba-trimestral-t{quarter}.jpg",
                created_at=period_date,
            ))
            db.session.commit()
            db.session.query(AuditEvent).delete()
            db.session.commit()

        response = client.get(
            f"/api/reportes/trimestral/excel?year={current_year}&quarter={quarter}",
            headers=_admin_headers(app),
        )

        assert response.status_code == 404


def test_reporte_trimestral_con_reserva_completa_se_descarga(client, app):
    now = datetime.utcnow()
    quarter = (now.month - 1) // 3 + 1
    quarter_start_month = (quarter - 1) * 3 + 1
    period_date = datetime(now.year, quarter_start_month, 15)
    with app.app_context():
        admin = Usuarios.query.first()
        db.session.query(AuditEvent).delete()
        db.session.add(Reserva(
            id_cliente=admin.idUsuario,
            id_administrador=admin.idUsuario,
            fecha_reserva=period_date.date(),
            fecha_evento=period_date.date(),
            fecha_inicio=period_date.date(),
            fecha_fin=period_date.date(),
            estado="Pendiente",
            created_at=period_date,
            updated_at=period_date,
        ))
        db.session.commit()
        db.session.query(AuditEvent).delete()
        db.session.commit()

    response = client.get(
        f"/api/reportes/trimestral/excel?year={now.year}&quarter={quarter}",
        headers=_admin_headers(app),
    )

    assert response.status_code == 200
    assert response.mimetype == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def test_reporte_trimestral_con_reserva_incompleta_no_se_descarga(client, app):
    now = datetime.utcnow()
    quarter = (now.month - 1) // 3 + 1
    quarter_start_month = (quarter - 1) * 3 + 1
    period_date = datetime(now.year, quarter_start_month, 15)
    with app.app_context():
        admin = Usuarios.query.first()
        reserva = Reserva(
            id_cliente=admin.idUsuario,
            id_administrador=admin.idUsuario,
            fecha_reserva=period_date.date(),
            fecha_evento=period_date.date(),
            fecha_inicio=period_date.date(),
            fecha_fin=period_date.date(),
            estado="Pendiente",
            created_at=period_date,
            updated_at=period_date,
        )
        db.session.add(reserva)
        db.session.commit()
        db.session.query(Reserva).filter_by(idReserva=reserva.idReserva).update({
            Reserva.estado: None,
        })
        db.session.commit()
        db.session.query(AuditEvent).delete()
        db.session.commit()

    response = client.get(
        f"/api/reportes/trimestral/excel?year={now.year}&quarter={quarter}",
        headers=_admin_headers(app),
    )

    assert response.status_code == 422
    assert "incompletos" in response.get_json()["message"]


def test_reporte_trimestral_limita_a_los_dos_ultimos_anios(client, app):
    year_outside_range = datetime.utcnow().year - 2
    response = client.get(
        f"/api/reportes/trimestral/excel?year={year_outside_range}&quarter=1",
        headers=_admin_headers(app),
    )

    assert response.status_code == 400
    assert "dos años calendario más recientes" in response.get_json()["message"]


def test_formulario_registra_validacion_fallida_sin_guardar_valores(client, app):
    sensitive_value = "no-debe-quedar-en-auditoria"
    response = client.post(
        "/api/roles",
        json={"campo_extra": sensitive_value},
        headers=_admin_headers(app),
    )

    assert response.status_code == 400
    with app.app_context():
        event = AuditEvent.query.filter_by(
            entity_type="roles.create_rol",
            action="invalid",
        ).order_by(AuditEvent.idAuditEvent.desc()).first()
        assert event is not None
        assert event.changes["submitted_fields"] == ["campo_extra"]
        assert event.changes["missing_fields"] == ["nombre"]
        assert sensitive_value not in str(event.changes)


def test_formulario_registra_operacion_exitosa(client, app):
    response = client.post(
        "/api/roles",
        json={"nombre": "Rol de demostración"},
        headers=_admin_headers(app),
    )

    assert response.status_code == 201
    with app.app_context():
        event = AuditEvent.query.filter_by(
            entity_type="Roles",
            action="create",
        ).order_by(AuditEvent.idAuditEvent.desc()).first()
        assert event is not None
        assert event.changes["after"]["nombre"] == "Rol de demostración"


def test_login_registra_campos_faltantes(client, app):
    response = client.post("/api/login", json={"correo": "demo@example.com"})

    assert response.status_code == 400
    with app.app_context():
        event = AuditEvent.query.filter_by(
            entity_type="auth.login",
            action="invalid",
        ).order_by(AuditEvent.idAuditEvent.desc()).first()
        assert event is not None
        assert event.changes["missing_fields"] == ["Contrasena"]
