cmake_minimum_required(VERSION 3.20)
project(uvc_option_c)

find_package(ament_cmake REQUIRED)

install(DIRECTORY config launch models worlds
  DESTINATION share/${PROJECT_NAME})
install(FILES README.md DESTINATION share/${PROJECT_NAME})
install(PROGRAMS scripts/wheel_odom_covariance.py scripts/benchmark_slam.py
  DESTINATION lib/${PROJECT_NAME})

ament_package()
