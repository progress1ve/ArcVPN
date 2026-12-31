from aiogram import Router

from .start import router as start_router
from .keys import router as keys_router
from .devices import router as devices_router
from .trial import router as trial_router
from .tariffs import router as tariffs_router
from .lifecycle import router as lifecycle_router

# These are packages/modules that were explicitly standalone
from .referral import router as referral_router
from .payments import router as payments_router
from .topup import router as topup_router
from .promocode import router as promocode_router

router = Router()

# Порядок важен: специфичные роутеры с deep_link должны идти перед общим start_router
# Clear stale device prompts before moving to another user screen.
router.include_router(devices_router)
router.include_router(payments_router)
router.include_router(referral_router)
router.include_router(topup_router)
router.include_router(promocode_router)
router.include_router(start_router)
router.include_router(lifecycle_router)
router.include_router(keys_router)
router.include_router(trial_router)
router.include_router(tariffs_router)

__all__ = ["router"]
